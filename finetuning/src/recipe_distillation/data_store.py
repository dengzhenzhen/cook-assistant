"""T03 SQLite provenance ledger and immutable JSONL snapshot export."""

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .contract import TaskMode

SCHEMA_VERSION = "1.0"
LAYERS = ("raw", "clean", "labeled", "reviewed", "splits")
SENSITIVE_FRAGMENTS = ("token", "secret", "password", "authorization", "cookie", "credential")
SAFE_TOKEN_STATS = {
    "tokencount", "inputtokencount", "outputtokencount", "totaltokencount",
    "inputtokens", "outputtokens", "totaltokens", "tokenbudget", "maxtokens",
}
SAFE_TOKENIZER_METADATA = {"tokenizer", "tokenizerversion", "tokenizersha256", "tokenizervocabsize"}
SENSITIVE_TEXT = re.compile(
    r"(?i)(bearer\s+\S+|sk-[A-Za-z0-9_-]{12,}|"
    r"(?:api[_-]?key|password|secret|token)\s*[:=]\s*\S+)"
)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include UTC offset")
    return value.astimezone(timezone.utc)


def _safe(value: object) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if _sensitive_key(str(key)):
                raise ValueError(f"sensitive field is forbidden: {key}")
            _safe(item)
    elif isinstance(value, list):
        for item in value:
            _safe(item)
    elif isinstance(value, str) and SENSITIVE_TEXT.search(value):
        raise ValueError("credential-like text is forbidden")


def _sensitive_key(key: str) -> bool:
    compact = re.sub(r"[^a-z0-9]", "", key.lower())
    if compact in SAFE_TOKEN_STATS or compact in SAFE_TOKENIZER_METADATA:
        return False
    if any(fragment in compact for fragment in SENSITIVE_FRAGMENTS):
        return True
    return (compact.endswith("key") or compact.startswith("key")
            or any(prefix + "key" in compact for prefix in ("api", "private", "access", "client")))


def _json(value: object) -> str:
    _safe(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class SourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=120)
    family_id: str = Field(min_length=1, max_length=120)
    url: str = Field(pattern=r"^https?://[^/\s]+", max_length=2048)
    fetched_at: datetime
    license_basis: str = Field(min_length=1, max_length=1000)
    raw_text: str = Field(min_length=1, max_length=20000)

    @field_validator("url")
    @classmethod
    def reject_url_credentials(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.username or parsed.password or any(
            _sensitive_key(key) for key, _ in parse_qsl(parsed.query)
        ):
            raise ValueError("URL credentials are forbidden")
        return value

    @field_validator("fetched_at")
    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        return _utc(value)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field_path: str = Field(min_length=1)
    quote: str = Field(min_length=1)


class RawPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)


class CleanPayload(RawPayload):
    pass


class LabeledPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: dict
    teacher_model: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    evidence: list[Evidence]
    estimated_fields: list[str]


class ReviewedPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviewer_id: str = Field(min_length=1)
    decision: Literal["approved", "rejected", "needs_edit"]
    reviewed_at: datetime
    corrected_label: dict | None = None

    @field_validator("reviewed_at")
    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        return _utc(value)


class SplitPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    split: Literal["train", "validation", "test", "challenge"]


PAYLOAD_MODELS = {
    "raw": RawPayload,
    "clean": CleanPayload,
    "labeled": LabeledPayload,
    "reviewed": ReviewedPayload,
    "splits": SplitPayload,
}


class DataStore:
    def __init__(self, database: Path):
        database.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(database, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS sources (
                source_id TEXT NOT NULL, version INTEGER NOT NULL, family_id TEXT NOT NULL,
                url TEXT NOT NULL, fetched_at TEXT NOT NULL, license_basis TEXT NOT NULL,
                content_hash TEXT NOT NULL, raw_text TEXT NOT NULL,
                PRIMARY KEY (source_id, version)
            );
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, source_version INTEGER NOT NULL,
                mode TEXT NOT NULL, pipeline_version TEXT NOT NULL,
                UNIQUE (source_id, source_version, mode, pipeline_version),
                FOREIGN KEY (source_id, source_version) REFERENCES sources(source_id, version)
            );
            CREATE TABLE IF NOT EXISTS stages (
                task_id TEXT NOT NULL, layer TEXT NOT NULL, status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0, payload_json TEXT, error_code TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (task_id, layer),
                FOREIGN KEY (task_id) REFERENCES tasks(task_id)
            );
        """)

    def close(self) -> None:
        self.connection.close()

    @contextmanager
    def atomic_write(self):
        """Serialize writes and preserve the caller's transaction inside store operations."""
        if self.connection.in_transaction:
            self.connection.execute("SAVEPOINT recipe_store_write")
            try:
                yield
            except BaseException:
                self.connection.execute("ROLLBACK TO recipe_store_write")
                raise
            finally:
                self.connection.execute("RELEASE recipe_store_write")
            return

        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise

    def import_source(self, source: SourceInput) -> tuple[int, bool]:
        """Return (version, created); only a changed latest text creates a new version."""
        _safe(source.model_dump(mode="json"))
        content_hash = hashlib.sha256(source.raw_text.encode()).hexdigest()
        with self.atomic_write():
            last = self.connection.execute(
                "SELECT * FROM sources WHERE source_id=? ORDER BY version DESC LIMIT 1",
                (source.source_id,),
            ).fetchone()
            if last and last["family_id"] != source.family_id:
                raise ValueError("source family cannot change across versions")
            if (last and last["content_hash"] == content_hash
                    and last["url"] == source.url
                    and last["license_basis"] == source.license_basis):
                return last["version"], False
            version = (last["version"] + 1) if last else 1
            self.connection.execute(
                "INSERT INTO sources VALUES (?,?,?,?,?,?,?,?)",
                (source.source_id, version, source.family_id, source.url,
                 source.fetched_at.isoformat(), source.license_basis,
                 content_hash, source.raw_text),
            )
            return version, True

    def create_task(self, source_id: str, source_version: int, mode: TaskMode,
                    pipeline_version: str) -> str:
        if not pipeline_version.strip():
            raise ValueError("pipeline_version is required")
        source = self.connection.execute(
            "SELECT raw_text FROM sources WHERE source_id=? AND version=?",
            (source_id, source_version),
        ).fetchone()
        if source is None:
            raise ValueError("unknown source version")
        mode = TaskMode(mode)
        task_id = hashlib.sha256(
            _json([source_id, source_version, mode.value, pipeline_version]).encode()
        ).hexdigest()[:32]
        now = datetime.now(timezone.utc).isoformat()
        with self.atomic_write():
            self.connection.execute(
                "INSERT OR IGNORE INTO tasks VALUES (?,?,?,?,?)",
                (task_id, source_id, source_version, mode.value, pipeline_version),
            )
            self.connection.execute(
                "INSERT OR IGNORE INTO stages VALUES (?,?,?,?,?,?,?)",
                (task_id, "raw", "succeeded", 1,
                 _json(RawPayload(text=source["raw_text"]).model_dump()), None, now),
            )
        return task_id

    def stage(self, task_id: str, layer: str) -> dict | None:
        if layer not in LAYERS:
            raise ValueError("unknown layer")
        row = self.connection.execute(
            "SELECT * FROM stages WHERE task_id=? AND layer=?", (task_id, layer)
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        payload_json = result.pop("payload_json")
        result["payload"] = json.loads(payload_json) if payload_json else None
        return result

    def claim_stage(self, task_id: str, layer: str, max_attempts: int = 3) -> bool:
        if layer not in LAYERS[1:] or max_attempts < 1:
            raise ValueError("invalid layer or retry budget")
        previous = LAYERS[LAYERS.index(layer) - 1]
        with self.atomic_write():
            prior = self.stage(task_id, previous)
            if prior is None or prior["status"] != "succeeded":
                raise ValueError("previous layer must succeed first")
            if layer == "splits" and prior["payload"]["decision"] != "approved":
                raise ValueError("only approved reviews may enter splits")
            current = self.stage(task_id, layer)
            if current and (current["status"] not in {"failed", "pending"}
                            or current["attempts"] >= max_attempts):
                return False
            now = datetime.now(timezone.utc).isoformat()
            self.connection.execute(
                "INSERT INTO stages VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(task_id,layer) DO UPDATE SET status='running', "
                "attempts=attempts+1, error_code=NULL, updated_at=excluded.updated_at",
                (task_id, layer, "running", 1, None, None, now),
            )
            return True

    def complete_stage(self, task_id: str, layer: str, payload: dict) -> None:
        if layer not in LAYERS[1:]:
            raise ValueError("invalid completion layer")
        parsed = PAYLOAD_MODELS[layer].model_validate(payload).model_dump(mode="json")
        _safe(parsed)
        with self.atomic_write():
            if not self._set_running(task_id, layer, "succeeded", _json(parsed), None):
                raise ValueError("stage is not running")

    def fail_stage(self, task_id: str, layer: str, error_code: str) -> None:
        if layer not in LAYERS[1:] or not error_code.strip():
            raise ValueError("invalid failure")
        _safe(error_code)
        with self.atomic_write():
            if not self._set_running(task_id, layer, "failed", None, error_code):
                raise ValueError("stage is not running")

    def recover_running(self, error_code: str = "interrupted") -> int:
        """Mark interrupted work retryable after a process crash; attempts remain counted."""
        if not error_code.strip():
            raise ValueError("error_code is required")
        _safe(error_code)
        with self.atomic_write():
            cursor = self.connection.execute(
                "UPDATE stages SET status='failed', error_code=?, updated_at=? "
                "WHERE status='running'",
                (error_code, datetime.now(timezone.utc).isoformat()),
            )
            return cursor.rowcount

    def _set_running(self, task_id: str, layer: str, status: str,
                     payload_json: str | None, error_code: str | None) -> bool:
        cursor = self.connection.execute(
            "UPDATE stages SET status=?, payload_json=?, error_code=?, updated_at=? "
            "WHERE task_id=? AND layer=? AND status='running'",
            (status, payload_json, error_code, datetime.now(timezone.utc).isoformat(),
             task_id, layer),
        )
        return cursor.rowcount == 1

    def export_snapshot(self, root: Path, version: str, config: dict,
                        parent_version: str | None = None) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
            raise ValueError("invalid snapshot version")
        if parent_version is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", parent_version):
            raise ValueError("invalid parent snapshot version")
        _safe(config)
        if root.is_symlink():
            raise ValueError("snapshot root cannot be a symlink")
        target = root / version
        if target.exists():
            raise FileExistsError("snapshot is immutable")
        if parent_version is not None:
            parent = root / parent_version
            manifest = parent / "manifest.json"
            if (parent.is_symlink() or manifest.is_symlink() or not manifest.is_file()
                    or parent.resolve().parent != root.resolve()):
                raise ValueError("parent snapshot does not exist within root")
        temp = root / f".{version}.tmp"
        if temp.exists():
            raise FileExistsError("unfinished snapshot temp directory exists")
        root.mkdir(parents=True, exist_ok=True)
        temp.mkdir()
        try:
            files = {}
            for layer in LAYERS:
                rows = self.connection.execute("""
                    SELECT t.task_id,t.mode,t.pipeline_version,s.*,g.payload_json
                    FROM stages g JOIN tasks t ON t.task_id=g.task_id
                    JOIN sources s ON s.source_id=t.source_id AND s.version=t.source_version
                    WHERE g.layer=? AND g.status='succeeded' ORDER BY t.task_id
                """, (layer,)).fetchall()
                path = temp / f"{layer}.jsonl"
                with path.open("w", encoding="utf-8", newline="\n") as stream:
                    for row in rows:
                        item = {"schema_version": SCHEMA_VERSION, "task_id": row["task_id"],
                                "mode": row["mode"], "pipeline_version": row["pipeline_version"],
                                "source_id": row["source_id"], "source_version": row["version"],
                                "family_id": row["family_id"], "url": row["url"],
                                "fetched_at": row["fetched_at"], "license_basis": row["license_basis"],
                                "content_hash": row["content_hash"], "raw_text": row["raw_text"],
                                "layer": layer, "payload": json.loads(row["payload_json"])}
                        stream.write(_json(item) + "\n")
                files[path.name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            manifest = {"schema_version": SCHEMA_VERSION, "version": version,
                        "parent_version": parent_version, "config": config, "files": files,
                        "total_records": sum(entry["count"] for entry in files.values())}
            (temp / "manifest.json").write_text(_json(manifest) + "\n", encoding="utf-8")
            temp.rename(target)
        except Exception:
            for path in temp.glob("*"):
                path.unlink()
            temp.rmdir()
            raise
        return target


def verify_snapshot(path: Path) -> dict:
    if path.is_symlink() or not path.is_dir():
        raise ValueError("snapshot path must be a real directory")
    manifest_path = path / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("snapshot manifest cannot be a symlink")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["schema_version"] != SCHEMA_VERSION:
        raise ValueError("unsupported snapshot schema")
    _safe(manifest)
    expected_files = {f"{layer}.jsonl" for layer in LAYERS}
    if set(manifest["files"]) != expected_files:
        raise ValueError("snapshot manifest must list exactly the known layer files")
    for name, expected in manifest["files"].items():
        if (type(expected["count"]) is not int or expected["count"] < 0
                or not isinstance(expected["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", expected["sha256"])):
            raise ValueError(f"invalid manifest count or hash: {name}")
    if (type(manifest.get("total_records")) is not int or manifest["total_records"] < 0
            or manifest["total_records"] != sum(entry["count"] for entry in manifest["files"].values())):
        raise ValueError("snapshot total record count mismatch")
    for name, expected in manifest["files"].items():
        data_path = path / name
        if data_path.is_symlink() or data_path.resolve().parent != path.resolve():
            raise ValueError("snapshot file must remain within snapshot directory")
        content = data_path.read_bytes()
        if hashlib.sha256(content).hexdigest() != expected["sha256"]:
            raise ValueError(f"snapshot hash mismatch: {name}")
        lines = content.splitlines()
        if len(lines) != expected["count"]:
            raise ValueError(f"snapshot count mismatch: {name}")
        for line in lines:
            item = json.loads(line)
            if item.get("schema_version") != SCHEMA_VERSION or item.get("layer") != name.removesuffix(".jsonl"):
                raise ValueError(f"snapshot layer/schema mismatch: {name}")
            _safe(item)
    return manifest
