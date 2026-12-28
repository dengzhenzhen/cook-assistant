"""Prepare an unsigned T06 cohort from a frozen queue and pinned history pairs."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .cleaning import clean_text, jaccard, ngrams, normalized_hash, quarantine_reason
from .contract import TaskMode
from .data_store import DataStore, SourceInput

FORMAT_VERSION = "t06-versioned-calibration-prepare-1"
PIPELINE_VERSION = "t05-import-1.0"
PINNED_INPUT_HASHES = {
    "original_provenance": "f998abf025340388d73636c056c2b237d977563d759be81dc9e6f7b34b6966c5",
    "history_manifest": "7f4c8308fb32fea4dd68ab1512eaf23d1a30805faef4c0a54e62ac607602539a",
    "current_manifest": "ed6df091a766f456afb78f9ec174f66a3767edf7ac97dadde46a6627e424fa05",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _jsonl(path: Path) -> tuple[bytes, list[dict]]:
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise ValueError(f"JSONL needs a final newline: {path}")
    rows = [json.loads(line) for line in data.splitlines() if line]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("JSONL rows must be objects")
    return data, rows


def _file(data: bytes, count: int) -> dict:
    return {"count": count, "sha256": _sha(data)}


def _encode_rows(rows: list[dict]) -> bytes:
    return b"".join((json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode()
                    for row in rows)


def _check_original(store: DataStore, manifest: dict, provenance: dict,
                    clean_bytes: bytes, clean_rows: list[dict],
                    queue_bytes: bytes, queue_rows: list[dict]) -> None:
    if (manifest.get("clean_version") != "t06-1.0" or
            provenance.get("clean_version") != manifest.get("clean_version") or
            provenance.get("files") != manifest.get("files") or
            not provenance.get("input_commit") or
            not provenance.get("input_dataset_sha256") or
            len(clean_rows) != 60 or len(queue_rows) != 100 or
            manifest["files"]["clean.jsonl"] != _file(clean_bytes, len(clean_rows)) or
            manifest["files"]["review_pairs.jsonl"] != _file(queue_bytes, len(queue_rows))):
        raise ValueError("original T06 manifest/provenance/files mismatch")
    if (store.connection.execute("SELECT count(*) FROM sources").fetchone()[0] != 60 or
            store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0] != 60):
        raise ValueError("original database does not contain exactly the frozen 60 sources/tasks")
    by_task = {}
    for row in clean_rows:
        if row["task_id"] in by_task:
            raise ValueError("duplicate original clean task")
        by_task[row["task_id"]] = row
        source = store.connection.execute(
            "SELECT * FROM sources WHERE source_id=? AND version=?",
            (row["source_id"], row["source_version"]),
        ).fetchone()
        task = store.connection.execute("SELECT * FROM tasks WHERE task_id=?",
                                        (row["task_id"],)).fetchone()
        stage = store.stage(row["task_id"], "clean")
        if (source is None or task is None or stage is None or stage["status"] != "succeeded" or
                task["source_id"] != row["source_id"] or
                task["source_version"] != row["source_version"] or
                task["mode"] != TaskMode.RETRIEVE_BY_NAME.value or
                source["content_hash"] != row["raw_hash"] or
                _sha(source["raw_text"].encode()) != row["raw_hash"] or
                source["url"] != row["url"] or
                source["family_id"] != row["original_family_id"] or
                clean_text(source["raw_text"]) != row["clean_text"] or
                stage["payload"]["text"] != row["clean_text"] or
                _sha(row["clean_text"].encode()) != row["clean_hash"]):
            raise ValueError("original T06 clean row differs from database")
    keys = set()
    for pair in queue_rows:
        key = (pair["left"], pair["right"])
        if key in keys:
            raise ValueError("duplicate original pair")
        keys.add(key)
        for side in ("left", "right"):
            row = by_task.get(pair[side])
            if row is None or row["source_id"] != pair[f"{side}_source_id"] or (
                    row["source_version"] != pair[f"{side}_version"]):
                raise ValueError("original pair is not bound to clean source")


def _history(queue_bytes: bytes, queue_rows: list[dict], manifest: dict,
             worksheet: Path) -> list[dict]:
    if (len(queue_rows) != 24 or manifest.get("pair_count") != 24 or
            manifest.get("queue_sha256") != _sha(queue_bytes) or
            manifest.get("pairs") != queue_rows or
            manifest.get("calibration_signed_off") is not False):
        raise ValueError("pinned history queue/manifest mismatch")
    with worksheet.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != len(queue_rows):
        raise ValueError("history worksheet row count mismatch")
    seen = set()
    for pair, row in zip(queue_rows, rows, strict=True):
        key = (pair["left"], pair["right"])
        if key in seen:
            raise ValueError("duplicate history pair")
        seen.add(key)
        for field in ("left", "right", "left_source_id", "right_source_id",
                      "left_version", "right_version", "left_url", "right_url"):
            if row[field] != str(pair[field]):
                raise ValueError("history worksheet identity mismatch")
        for side in ("left", "right"):
            if _sha(row[f"{side}_raw_text"].encode()) != pair[f"{side}_sha256"]:
                raise ValueError("history worksheet source hash mismatch")
            if pair[side] != f"{pair[f'{side}_source_id']}@{pair[f'{side}_version']}":
                raise ValueError("history commit identity mismatch")
            if f"/blob/{pair[f'{side}_version']}/" not in pair[f"{side}_url"]:
                raise ValueError("history URL does not pin its commit")
        left = clean_text(row["left_raw_text"])
        right = clean_text(row["right_raw_text"])
        if (quarantine_reason(row["left_raw_text"], left, pair["left_url"]) or
                quarantine_reason(row["right_raw_text"], right, pair["right_url"])):
            raise ValueError("history source fails T06 structure check")
        if (round(jaccard(ngrams(left), ngrams(right)), 6) != pair["similarity"] or
                (normalized_hash(left) == normalized_hash(right)) != pair["exact"]):
            raise ValueError("history similarity/exact mismatch")
    return rows


def _stage_clean(store: DataStore, task: str, text: str) -> None:
    previous = store.stage(task, "clean")
    if previous:
        if previous["status"] != "succeeded" or previous["payload"]["text"] != text:
            raise ValueError("existing clean stage differs from pinned source")
        return
    if not store.claim_stage(task, "clean"):
        raise ValueError("cannot claim new clean stage")
    store.complete_stage(task, "clean", {"text": text})


def prepare(original_database: Path, original_manifest: Path, original_provenance: Path,
            original_clean: Path, original_queue: Path, history_manifest: Path,
            history_queue: Path, history_worksheet: Path, current_sources: Path,
            current_manifest: Path, output_dir: Path) -> dict:
    """Write an immutable unsigned bundle; no review decision is created."""
    if output_dir.exists():
        raise FileExistsError("calibration prepare output is immutable")
    original_manifest_bytes = original_manifest.read_bytes()
    original_provenance_bytes = original_provenance.read_bytes()
    history_manifest_bytes = history_manifest.read_bytes()
    worksheet_bytes = history_worksheet.read_bytes()
    current_manifest_bytes = current_manifest.read_bytes()
    for name, content in (("original_provenance", original_provenance_bytes),
                          ("history_manifest", history_manifest_bytes),
                          ("current_manifest", current_manifest_bytes)):
        if _sha(content) != PINNED_INPUT_HASHES[name]:
            raise ValueError(f"{name} differs from the tracked frozen evidence")
    current_bytes, current_rows = _jsonl(current_sources)
    original_clean_bytes, clean_rows = _jsonl(original_clean)
    original_queue_bytes, queue_rows = _jsonl(original_queue)
    history_queue_bytes, history_rows = _jsonl(history_queue)
    original_meta = json.loads(original_manifest_bytes)
    original_prov = json.loads(original_provenance_bytes)
    history_meta = json.loads(history_manifest_bytes)
    current_meta = json.loads(current_manifest_bytes)
    if (current_meta.get("dataset_sha256") != _sha(current_bytes) or
            current_meta.get("commit") != original_prov.get("input_commit") or
            current_meta.get("parent_dataset_sha256") !=
            original_prov.get("input_dataset_sha256")):
        raise ValueError("current source bundle is not pinned to original provenance")
    history_worksheet_rows = _history(history_queue_bytes, history_rows,
                                      history_meta, history_worksheet)
    current_by_id = {row["source_id"]: row for row in current_rows}
    if len(current_by_id) != len(current_rows):
        raise ValueError("duplicate current source ID")
    materialized_at = datetime.now(timezone.utc)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}-", dir=output_dir.parent))
    store = None
    try:
        source_db = sqlite3.connect(f"file:{original_database.resolve()}?mode=ro", uri=True)
        try:
            target_db = sqlite3.connect(temp / "sources.sqlite")
            try:
                source_db.backup(target_db)
            finally:
                target_db.close()
        finally:
            source_db.close()
        store = DataStore(temp / "sources.sqlite")
        _check_original(store, original_meta, original_prov, original_clean_bytes,
                        clean_rows, original_queue_bytes, queue_rows)
        original_by_source = {row["source_id"]: row for row in clean_rows}
        mapped = []
        new_clean = []
        new_pairs = []
        seen_versions = set()
        for pair, worksheet_row in zip(history_rows, history_worksheet_rows, strict=True):
            side_map = {}
            for side in ("right", "left"):
                source_id = pair[f"{side}_source_id"]
                source_meta = current_by_id.get(source_id)
                if source_meta is None or source_meta["content_hash"] != pair["right_sha256"]:
                    raise ValueError("current source bundle does not pin history right side")
                raw = worksheet_row[f"{side}_raw_text"]
                url = pair[f"{side}_url"]
                if side == "right":
                    if (source_meta["url"] != url or source_meta["raw_text"] != raw):
                        raise ValueError("current source bundle differs from history worksheet")
                    source = SourceInput(**{key: source_meta[key] for key in (
                        "source_id", "family_id", "url", "fetched_at", "license_basis", "raw_text")})
                else:
                    source = SourceInput(source_id=source_id,
                        family_id=source_meta["family_id"], url=url,
                        fetched_at=materialized_at,
                        license_basis=source_meta["license_basis"], raw_text=raw)
                version, _ = store.import_source(source)
                record = store.connection.execute(
                    "SELECT * FROM sources WHERE source_id=? AND version=?", (source_id, version),
                ).fetchone()
                if record["content_hash"] != pair[f"{side}_sha256"] or record["url"] != url:
                    raise ValueError("numeric source version points to wrong pinned text")
                task = store.create_task(source_id, version, TaskMode.RETRIEVE_BY_NAME,
                                         PIPELINE_VERSION)
                clean = clean_text(raw)
                _stage_clean(store, task, clean)
                side_map[side] = {"task_id": task, "source_id": source_id,
                                  "source_version": version, "commit": pair[f"{side}_version"],
                                  "raw_hash": pair[f"{side}_sha256"],
                                  "clean_hash": _sha(clean.encode())}
                identity = (source_id, version)
                if identity not in seen_versions and source_id not in original_by_source:
                    seen_versions.add(identity)
                    family_id = "family-" + _sha(source_id.encode())[:24]
                    new_clean.append({"task_id": task, "source_id": source_id,
                        "source_version": version, "original_family_id": source_meta["family_id"],
                        "family_id": family_id, "url": url, "raw_hash": pair[f"{side}_sha256"],
                        "clean_text": clean, "clean_hash": _sha(clean.encode()),
                        "normalized_hash": normalized_hash(clean)})
                elif identity not in seen_versions and source_id in original_by_source:
                    original = original_by_source[source_id]
                    if original["source_version"] != version:
                        seen_versions.add(identity)
                        new_clean.append({**original, "task_id": task, "source_version": version,
                            "url": url, "raw_hash": pair[f"{side}_sha256"],
                            "clean_text": clean, "clean_hash": _sha(clean.encode()),
                            "normalized_hash": normalized_hash(clean)})
                    else:
                        if original["task_id"] != task or original["raw_hash"] != pair[f"{side}_sha256"]:
                            raise ValueError("overlapping original source changed")
                        seen_versions.add(identity)
            mapped.append({"historical_left": pair["left"], "historical_right": pair["right"],
                           "left": side_map["left"], "right": side_map["right"]})
            new_pairs.append({"left": side_map["left"]["task_id"],
                "right": side_map["right"]["task_id"],
                "left_source_id": side_map["left"]["source_id"],
                "right_source_id": side_map["right"]["source_id"],
                "left_version": side_map["left"]["source_version"],
                "right_version": side_map["right"]["source_version"],
                "left_url": pair["left_url"], "right_url": pair["right_url"],
                "left_sha256": pair["left_sha256"], "right_sha256": pair["right_sha256"],
                "similarity": pair["similarity"], "exact": pair["exact"],
                "human_label": None, "human_reviewed": False})
        if len(new_clean) != 44 or len(new_pairs) != 24:
            raise ValueError("history mapping did not produce 44 new sources and 24 pairs")
        store.close()
        store = None
        clean_data = original_clean_bytes + _encode_rows(new_clean)
        queue_data = original_queue_bytes + _encode_rows(new_pairs)
        mapping_data = _encode_rows(mapped)
        (temp / "clean.jsonl").write_bytes(clean_data)
        (temp / "review_pairs.jsonl").write_bytes(queue_data)
        (temp / "history_mapping.jsonl").write_bytes(mapping_data)
        files = {"clean.jsonl": _file(clean_data, len(clean_rows) + len(new_clean)),
                 "review_pairs.jsonl": _file(queue_data, len(queue_rows) + len(new_pairs)),
                 "history_mapping.jsonl": _file(mapping_data, len(mapped)),
                 "sources.sqlite": _file((temp / "sources.sqlite").read_bytes(),
                                         len(clean_rows) + len(new_clean))}
        version = output_dir.name
        inputs = {"original_manifest_sha256": _sha(original_manifest_bytes),
                  "original_provenance_sha256": _sha(original_provenance_bytes),
                  "original_database_sha256": _sha(original_database.read_bytes()),
                  "history_manifest_sha256": _sha(history_manifest_bytes),
                  "history_queue_sha256": _sha(history_queue_bytes),
                  "history_worksheet_sha256": _sha(worksheet_bytes),
                  "current_manifest_sha256": _sha(current_manifest_bytes),
                  "current_sources_sha256": _sha(current_bytes)}
        manifest = {"version": version, "clean_version": "t06-1.0",
                    "prepare_version": FORMAT_VERSION, "threshold": original_meta["threshold"],
                    "source_count": len(clean_rows) + len(new_clean),
                    "usable_count": len(clean_rows) + len(new_clean),
                    "human_reviewed_pairs": 0, "threshold_human_calibrated": False,
                    "calibration_signed_off": False, "training_eligible": False,
                    "history_materialized_at": materialized_at.isoformat(),
                    "history_fetched_at_semantics": "local_materialization_utc_not_remote_fetch",
                    "original_manifest_version": original_meta["version"],
                    "original_tracked_provenance_version": original_prov["version"],
                    "files": files, "inputs": inputs}
        (temp / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False,
            sort_keys=True, indent=2) + "\n", encoding="utf-8")
        source_refs = [{"source_id": row["source_id"],
                        "source_version": row["source_version"], "raw_hash": row["raw_hash"]}
                       for row in clean_rows + new_clean]
        source_refs.sort(key=lambda row: (row["source_id"], row["source_version"]))
        provenance = {"version": version, "clean_version": manifest["clean_version"],
                      "files": files, "input_commit": original_prov["input_commit"],
                      "input_dataset_sha256": _sha(_encode_rows(source_refs)),
                      "input_dataset_semantics": "sorted_source_id_version_raw_hash_jsonl",
                      "historical_evidence": inputs,
                      "history_fetched_at_semantics": manifest["history_fetched_at_semantics"],
                      "history_materialized_at": manifest["history_materialized_at"],
                      "purpose": "unsigned_history_calibration_prepare",
                      "calibration_signed_off": False, "training_eligible": False}
        (temp / "provenance-proposal.json").write_text(json.dumps(provenance,
            ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        if output_dir.exists():
            raise FileExistsError("calibration prepare output is immutable")
        temp.rename(output_dir)
        return manifest
    except Exception:
        if store is not None:
            store.close()
        shutil.rmtree(temp)
        raise
