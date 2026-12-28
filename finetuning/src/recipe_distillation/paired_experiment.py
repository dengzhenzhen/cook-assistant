"""Hash-pinned 100-case paired teacher execution with resumable outcome records."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from .data_store import DataStore
from .teacher import _calibration_sources

PLAN_FORMAT = "t08-pair-input-plan-1"
RUN_FORMAT = "t08-paired-run-1"
CASE_COUNT = 100
HEX_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as file:
        json.dump(value, file, ensure_ascii=False, sort_keys=True, allow_nan=False)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary = Path(file.name)
    os.replace(temporary, path)


@contextmanager
def _locked(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".run.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def load_pinned_plan(plan_path: Path, proof_path: Path, clean_path: Path) -> dict:
    """Require the exact signed proof and clean JSONL named by the shared plan."""
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if (plan.get("format") != PLAN_FORMAT or plan.get("status") != "PREPARED_NOT_RUN" or
            not isinstance(plan.get("cases"), list) or len(plan["cases"]) != CASE_COUNT or
            not isinstance(plan.get("proof_sha256"), str) or
            not isinstance(plan.get("clean_sha256"), str) or
            not HEX_SHA256.fullmatch(plan["proof_sha256"]) or
            not HEX_SHA256.fullmatch(plan["clean_sha256"])):
        raise ValueError("invalid 100-case input plan")
    if _sha(proof_path) != plan["proof_sha256"] or _sha(clean_path) != plan["clean_sha256"]:
        raise ValueError("paired plan proof or clean artifact hash mismatch")
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    if (not isinstance(proof, dict) or proof.get("format_version") != "t06-human-calibration-1"
            or not isinstance(proof.get("calibration"), dict)
            or not isinstance(proof.get("t06_manifest_sha256"), str)):
        raise ValueError("paired plan needs a versioned T06 human calibration proof")
    clean = {}
    for line in clean_path.read_text(encoding="utf-8").splitlines():
        if line:
            row = json.loads(line)
            key = (row["source_id"], row["source_version"])
            if key in clean:
                raise ValueError("duplicate clean source version")
            clean[key] = row
    seen = set()
    for case in plan["cases"]:
        if not isinstance(case, dict) or set(case) != {
            "source_id", "source_version", "family_id", "raw_hash", "clean_hash",
            "task_id", "sampling_stratum",
        }:
            raise ValueError("invalid paired case fields")
        key = (case["source_id"], case["source_version"])
        if key in seen:
            raise ValueError("duplicate paired source version")
        seen.add(key)
        row = clean.get(key)
        if (row is None or row.get("family_id") != case["family_id"] or
                row.get("task_id") != case["task_id"] or
                row.get("raw_hash") != case["raw_hash"] or
                row.get("clean_hash") != case["clean_hash"] or
                hashlib.sha256(row["clean_text"].encode()).hexdigest() != case["clean_hash"]):
            raise ValueError("paired case differs from pinned T06 clean row")
    return plan


def case_key(case: dict) -> str:
    value = [case["source_id"], case["source_version"], case["raw_hash"], case["clean_hash"]]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()[:24]


def verify_database_cases(store: DataStore, plan: dict) -> None:
    """Bind every planned task to the same raw and successful clean text in T03."""
    for case in plan["cases"]:
        row = store.connection.execute("""
            SELECT s.content_hash,s.raw_text,g.status,g.payload_json,t.pipeline_version FROM sources s
            JOIN tasks t ON t.source_id=s.source_id AND t.source_version=s.version
            JOIN stages g ON g.task_id=t.task_id AND g.layer='clean'
            WHERE t.task_id=? AND s.source_id=? AND s.version=?
        """, (case["task_id"], case["source_id"], case["source_version"])).fetchone()
        if (row is None or row["content_hash"] != case["raw_hash"] or
                not row["pipeline_version"].startswith("t05-") or
                hashlib.sha256(row["raw_text"].encode()).hexdigest() != case["raw_hash"] or
                row["status"] != "succeeded" or row["payload_json"] is None or
                hashlib.sha256(json.loads(row["payload_json"])["text"].encode()).hexdigest()
                != case["clean_hash"]):
            raise ValueError("planned source differs from T03 raw/clean stages")
        selected = store.connection.execute("""
            SELECT g.payload_json FROM tasks t JOIN stages g ON g.task_id=t.task_id
            WHERE t.source_id=? AND t.source_version=? AND t.pipeline_version LIKE 't05-%'
              AND g.layer='clean' AND g.status='succeeded'
            ORDER BY t.task_id LIMIT 1
        """, (case["source_id"], case["source_version"])).fetchone()
        if (selected is None or hashlib.sha256(
                json.loads(selected["payload_json"])["text"].encode()).hexdigest()
                != case["clean_hash"]):
            raise ValueError("TeacherPipeline-selected T05 clean differs from paired case")


def verify_calibrated_cases(store: DataStore, plan: dict, proof_path: Path) -> None:
    """Replay T08's authoritative signoff checks before dry-run or client setup."""
    calibrated = _calibration_sources(proof_path, store)
    for case in plan["cases"]:
        key = (case["source_id"], case["source_version"], case["clean_hash"])
        if key not in calibrated:
            raise ValueError("paired case is absent from calibrated T06 clean version")


class PairedRun:
    """Executor callbacks return one candidate/rejection record; runner never drops a case."""

    def __init__(self, root: Path, plan: dict, plan_sha256: str, providers: dict[str, dict]):
        if (len(providers) != 2 or any(not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name)
                                       for name in providers)):
            raise ValueError("paired run requires two named providers")
        for name, spec in providers.items():
            if (not isinstance(spec, dict) or not isinstance(spec.get("config_sha256"), str) or
                    not HEX_SHA256.fullmatch(spec["config_sha256"]) or
                    not isinstance(spec.get("t19_plan_sha256"), str) or
                    not HEX_SHA256.fullmatch(spec["t19_plan_sha256"]) or
                    spec.get("provider") != name):
                raise ValueError("provider needs pinned config and separate T19 plan")
        self.root = root
        self.plan = plan
        self.providers = dict(sorted(providers.items()))
        self.manifest = {"format": RUN_FORMAT, "status": "PREPARED_NOT_RUN",
                         "plan_sha256": plan_sha256, "proof_sha256": plan["proof_sha256"],
                         "clean_sha256": plan["clean_sha256"], "case_count": CASE_COUNT,
                         "providers": self.providers, "human_field_adjudication": "PENDING"}

    def _initialize(self) -> sqlite3.Connection:
        path = self.root / "manifest.json"
        if path.exists():
            if json.loads(path.read_text(encoding="utf-8")) != self.manifest:
                raise ValueError("paired run manifest changed on resume")
        else:
            if (self.root / "outcomes").exists():
                raise ValueError("outcomes exist without a run manifest")
            _atomic_json(path, self.manifest)
        ledger_path = self.root / "outcomes.sqlite"
        if not ledger_path.exists() and (self.root / "outcomes").exists():
            raise ValueError("outcome exports exist without authoritative SQLite rows")
        db = sqlite3.connect(ledger_path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS run_identity (
                id INTEGER PRIMARY KEY CHECK (id=1), manifest_sha256 TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS paired_outcomes (
                case_index INTEGER NOT NULL, provider TEXT NOT NULL,
                payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
                PRIMARY KEY (case_index, provider)
            );
        """)
        digest = hashlib.sha256(json.dumps(self.manifest, sort_keys=True).encode()).hexdigest()
        saved = db.execute("SELECT manifest_sha256 FROM run_identity WHERE id=1").fetchone()
        if saved and saved["manifest_sha256"] != digest:
            db.close()
            raise ValueError("SQLite run identity differs from pinned manifest")
        if saved is None:
            with db:
                db.execute("INSERT INTO run_identity VALUES (1,?)", (digest,))
        return db

    def prepare(self) -> dict:
        """Write a reviewable zero-call manifest and denominator summary."""
        with _locked(self.root):
            db = self._initialize()
            try:
                summary = self.summary(db)
                _atomic_json(self.root / "summary.json", summary)
                return summary
            finally:
                db.close()

    def _path(self, index: int, provider: str) -> Path:
        return self.root / "outcomes" / f"{index:03d}-{provider}.json"

    def run(self, executors: dict[str, Callable[[dict], dict]]) -> dict:
        if not executors or not set(executors) <= set(self.providers):
            raise ValueError("one or both pinned provider executors are required")
        with _locked(self.root):
            db = self._initialize()
            try:
                # Check every existing export, including the unselected provider,
                # before adding outcomes to a resumed paired run.
                self.summary(db)
                for index, case in enumerate(self.plan["cases"]):
                    for provider in sorted(executors):
                        path = self._path(index, provider)
                        saved = db.execute(
                            "SELECT payload_json FROM paired_outcomes WHERE case_index=? AND provider=?",
                            (index, provider),
                        ).fetchone()
                        if saved is not None or path.exists():
                            self._verify_outcome(path, index, provider, case, db)
                            continue
                        result = executors[provider](case)
                        if not isinstance(result, dict) or result.get("status") not in {
                            "candidate", "candidate_cached", "rejected", "blocked",
                        }:
                            raise ValueError("executor returned invalid status")
                        outcome = {**result, "format": RUN_FORMAT, "case_index": index,
                                   "case_key": case_key(case), "provider": provider}
                        payload = json.dumps(outcome, ensure_ascii=False, sort_keys=True,
                                             allow_nan=False)
                        digest = hashlib.sha256(payload.encode()).hexdigest()
                        with db:
                            db.execute("INSERT INTO paired_outcomes VALUES (?,?,?,?)",
                                       (index, provider, payload, digest))
                        _atomic_json(path, outcome)
                summary = self.summary(db)
                _atomic_json(self.root / "summary.json", summary)
                return summary
            finally:
                db.close()

    def _verify_outcome(self, path: Path, index: int, provider: str, case: dict,
                        db: sqlite3.Connection) -> dict:
        saved = db.execute(
            "SELECT payload_json,payload_sha256 FROM paired_outcomes "
            "WHERE case_index=? AND provider=?", (index, provider),
        ).fetchone()
        if saved is None:
            raise ValueError("outcome export has no authoritative SQLite row")
        if hashlib.sha256(saved["payload_json"].encode()).hexdigest() != saved["payload_sha256"]:
            raise ValueError("authoritative outcome row hash mismatch")
        authoritative = json.loads(saved["payload_json"])
        if not path.exists():
            _atomic_json(path, authoritative)
        value = json.loads(path.read_text(encoding="utf-8"))
        if (value.get("format") != RUN_FORMAT or value.get("case_index") != index or
                value.get("case_key") != case_key(case) or value.get("provider") != provider or
                value.get("status") not in {"candidate", "candidate_cached", "rejected", "blocked"} or
                value != authoritative):
            raise ValueError("outcome differs from pinned paired case")
        return value

    def summary(self, db: sqlite3.Connection | None = None) -> dict:
        owned = db is None
        if db is None:
            db = self._initialize()
        counts = {}
        try:
            for provider in self.providers:
                outcomes = []
                for index, case in enumerate(self.plan["cases"]):
                    path = self._path(index, provider)
                    saved = db.execute(
                        "SELECT 1 FROM paired_outcomes WHERE case_index=? AND provider=?",
                        (index, provider),
                    ).fetchone()
                    if saved is not None or path.exists():
                        outcomes.append(self._verify_outcome(path, index, provider, case, db))
                counts[provider] = {
                    "denominator": CASE_COUNT, "recorded": len(outcomes),
                    "pending": CASE_COUNT - len(outcomes),
                    "objective_valid": sum(item["status"] in {"candidate", "candidate_cached"}
                                           for item in outcomes),
                    "rejected": sum(item["status"] == "rejected" for item in outcomes),
                    "blocked": sum(item["status"] == "blocked" for item in outcomes),
                    "latency_ms_total": round(sum(item.get("latency_ms", 0) for item in outcomes), 3),
                    "input_tokens": sum(item.get("input_tokens", 0) for item in outcomes),
                    "output_tokens": sum(item.get("output_tokens", 0) for item in outcomes),
                    "estimated_cost_usd": round(sum(item.get("estimated_cost_usd", 0)
                                                     for item in outcomes), 9),
                }
            return {"format": RUN_FORMAT, "plan_sha256": self.manifest["plan_sha256"],
                    "cases": CASE_COUNT, "providers": counts,
                    "human_field_adjudication": "PENDING",
                    "teacher_choice": "UNDECIDED"}
        finally:
            if owned:
                db.close()
