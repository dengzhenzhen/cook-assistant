"""Assemble unsigned decisions against a verified T06 versioned cohort."""

from __future__ import annotations

import csv
import hashlib
import json
import runpy
import shutil
import sqlite3
import tempfile
from pathlib import Path

from .calibration import calibration_counts, read_jsonl, report
from .versioned_calibration import _history

PINNED_ORIGINAL_DECISIONS_SHA256 = (
    "913e65d6083820a3259e203abb194ecf34d60f93063b09476d56e049075b49c5"
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verified_file(path: Path, expected: dict) -> bytes:
    content = path.read_bytes()
    if _sha(content) != expected["sha256"] or len(content.splitlines()) != expected["count"]:
        raise ValueError(f"prepared artifact hash/count mismatch: {path.name}")
    return content


def _verify_prepared(prepared: Path, original_manifest: Path, original_clean: Path,
                     original_queue: Path, history_manifest: Path, history_queue: Path,
                     history_worksheet: Path) -> tuple[dict, list[dict], list[dict], bytes, bytes]:
    manifest_bytes = (prepared / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    if (manifest.get("prepare_version") != "t06-versioned-calibration-prepare-1" or
            manifest.get("source_count") != 104 or manifest.get("human_reviewed_pairs") != 0 or
            manifest.get("calibration_signed_off") is not False or
            manifest.get("training_eligible") is not False or
            manifest.get("clean_version") != "t06-1.0"):
        raise ValueError("prepared manifest is not an unsigned 104-source cohort")
    inputs = manifest["inputs"]
    if (inputs["original_manifest_sha256"] != _sha(original_manifest.read_bytes()) or
            inputs["history_manifest_sha256"] != _sha(history_manifest.read_bytes()) or
            inputs["history_queue_sha256"] != _sha(history_queue.read_bytes())):
        raise ValueError("original or historical frozen input changed")
    original = json.loads(original_manifest.read_text())
    original_clean_bytes = _verified_file(original_clean, original["files"]["clean.jsonl"])
    original_queue_bytes = _verified_file(original_queue,
                                          original["files"]["review_pairs.jsonl"])
    files = manifest["files"]
    clean_bytes = _verified_file(prepared / "clean.jsonl", files["clean.jsonl"])
    queue_bytes = _verified_file(prepared / "review_pairs.jsonl", files["review_pairs.jsonl"])
    mapping_bytes = _verified_file(prepared / "history_mapping.jsonl",
                                   files["history_mapping.jsonl"])
    if _sha((prepared / "sources.sqlite").read_bytes()) != files["sources.sqlite"]["sha256"]:
        raise ValueError("prepared database hash mismatch")
    if (not clean_bytes.startswith(original_clean_bytes) or
            not queue_bytes.startswith(original_queue_bytes) or
            files["clean.jsonl"]["count"] != 104 or
            files["review_pairs.jsonl"]["count"] != 124 or
            files["history_mapping.jsonl"]["count"] != 24):
        raise ValueError("prepared cohort no longer preserves frozen original prefix")
    proposal = json.loads((prepared / "provenance-proposal.json").read_text())
    if (proposal.get("version") != manifest["version"] or
            proposal.get("clean_version") != manifest["clean_version"] or
            proposal.get("files") != files or
            proposal.get("historical_evidence") != inputs or
            proposal.get("calibration_signed_off") is not False):
        raise ValueError("prepared provenance proposal differs from manifest")
    historical_rows = read_jsonl(history_queue)
    _history(history_queue.read_bytes(), historical_rows,
             json.loads(history_manifest.read_text()), history_worksheet)
    mapped = [json.loads(line) for line in mapping_bytes.splitlines()]
    queue = [json.loads(line) for line in queue_bytes.splitlines()]
    clean = [json.loads(line) for line in clean_bytes.splitlines()]
    by_task = {row["task_id"]: row for row in clean}
    if len(by_task) != len(clean):
        raise ValueError("prepared clean tasks are duplicated")
    with sqlite3.connect(prepared / "sources.sqlite") as db:
        db.row_factory = sqlite3.Row
        if (db.execute("SELECT count(*) FROM sources").fetchone()[0] != 104 or
                db.execute("SELECT count(*) FROM tasks").fetchone()[0] != 104):
            raise ValueError("prepared database count mismatch")
        for history, link, pair in zip(historical_rows, mapped, queue[100:], strict=True):
            if (link["historical_left"] != history["left"] or
                    link["historical_right"] != history["right"]):
                raise ValueError("history mapping identity mismatch")
            for side in ("left", "right"):
                ref = link[side]
                clean_row = by_task.get(ref["task_id"])
                source = db.execute("SELECT * FROM sources WHERE source_id=? AND version=?",
                                    (ref["source_id"], ref["source_version"])).fetchone()
                task = db.execute("SELECT * FROM tasks WHERE task_id=?", (ref["task_id"],)).fetchone()
                if (ref["commit"] != history[f"{side}_version"] or
                        ref["source_id"] != history[f"{side}_source_id"] or
                        ref["raw_hash"] != history[f"{side}_sha256"] or
                        pair[side] != ref["task_id"] or
                        pair[f"{side}_source_id"] != ref["source_id"] or
                        pair[f"{side}_version"] != ref["source_version"] or
                        clean_row is None or source is None or task is None or
                        task["source_id"] != ref["source_id"] or
                        task["source_version"] != ref["source_version"] or
                        source["content_hash"] != ref["raw_hash"] or
                        _sha(source["raw_text"].encode()) != ref["raw_hash"] or
                        source["url"] != history[f"{side}_url"] or
                        clean_row["raw_hash"] != ref["raw_hash"] or
                        clean_row["clean_hash"] != ref["clean_hash"]):
                    raise ValueError("prepared history source/task/queue binding mismatch")
            if pair["similarity"] != history["similarity"] or pair["exact"] != history["exact"]:
                raise ValueError("prepared history score changed")
    return manifest, queue, mapped, manifest_bytes, queue_bytes


def finalize(prepared_dir: Path, original_manifest: Path, original_clean: Path,
             original_queue: Path, original_decisions: Path, history_manifest: Path,
             history_queue: Path, history_worksheet: Path, output_dir: Path) -> dict:
    """Write immutable unsigned decisions and per-cohort diagnostics, never a proof."""
    if output_dir.exists():
        raise FileExistsError("finalized decision report is immutable")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}-", dir=output_dir.parent))
    try:
        worksheet_bytes = history_worksheet.read_bytes()
        worksheet_snapshot = temp / "worksheet-snapshot.csv"
        worksheet_snapshot.write_bytes(worksheet_bytes)
        history_queue_snapshot = temp / "history-queue-snapshot.jsonl"
        history_queue_snapshot.write_bytes(history_queue.read_bytes())
        history_manifest_snapshot = temp / "history-manifest-snapshot.json"
        history_manifest_snapshot.write_bytes(history_manifest.read_bytes())
        manifest, queue, mapped, manifest_bytes, queue_bytes = _verify_prepared(
            prepared_dir, original_manifest, original_clean, original_queue,
            history_manifest_snapshot, history_queue_snapshot, worksheet_snapshot,
        )
        original_bytes = original_decisions.read_bytes()
        if (_sha(original_bytes) != PINNED_ORIGINAL_DECISIONS_SHA256 or
                not original_bytes.endswith(b"\n")):
            raise ValueError("original 100 decisions differ from frozen receipt")
        original_snapshot = temp / "original-decisions.jsonl"
        original_snapshot.write_bytes(original_bytes)
        original_rows = read_jsonl(original_snapshot)
        if len(original_rows) != 100:
            raise ValueError("original 100 decisions are incomplete")
        calibration_counts(queue[:100], original_rows, manifest["threshold"])
        with worksheet_snapshot.open(encoding="utf-8-sig", newline="") as stream:
            submitted = sum(bool(row["human_label"].strip()) for row in csv.DictReader(stream))
        history_rows = []
        if submitted:
            importer = Path(__file__).resolve().parents[2] / "scripts/import_pair_reviews.py"
            import_reviews = runpy.run_path(str(importer))["import_reviews"]
            import_reviews(history_queue_snapshot, worksheet_snapshot,
                           temp / "imported-history.jsonl")
            history_rows = read_jsonl(temp / "imported-history.jsonl")
            (temp / "imported-history.jsonl").unlink()
        mapping = {(row["historical_left"], row["historical_right"]): row for row in mapped}
        converted = []
        for row in history_rows:
            link = mapping[(row["left"], row["right"])]
            converted.append({"left": link["left"]["task_id"],
                "right": link["right"]["task_id"],
                "left_source_id": link["left"]["source_id"],
                "right_source_id": link["right"]["source_id"],
                "left_version": link["left"]["source_version"],
                "right_version": link["right"]["source_version"],
                "human_label": row["human_label"], "human_reviewed": True,
                "reviewer_id": row["reviewer_id"], "reviewed_at": row["reviewed_at"]})
        added = b"".join((json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode()
                         for row in converted)
        decisions = temp / "decisions.jsonl"
        decisions.write_bytes(original_bytes + added)
        combined_rows = original_rows + converted
        counts = calibration_counts(queue, combined_rows, manifest["threshold"])
        queue_snapshot = temp / "review-pairs-snapshot.jsonl"
        manifest_snapshot = temp / "manifest-snapshot.json"
        queue_snapshot.write_bytes(queue_bytes)
        manifest_snapshot.write_bytes(manifest_bytes)
        diagnostic = report(queue_snapshot, decisions, manifest_snapshot)
        diagnostic["status"] = ("INCOMPLETE_HISTORY_REVIEW" if len(converted) < 24 else
                                "REVIEW_REQUIRED")
        diagnostic["cohorts"] = {
            "original": calibration_counts(queue[:100], original_rows, manifest["threshold"]),
            "history": calibration_counts(queue[100:], converted, manifest["threshold"]),
        }
        diagnostic["reviewed_pair_count"] = counts["reviewed_pair_count"]
        diagnostic["history_unreviewed_pair_count"] = 24 - len(converted)
        diagnostic["prepared_manifest_sha256"] = _sha(manifest_bytes)
        diagnostic["history_worksheet_sha256"] = _sha(worksheet_bytes)
        diagnostic["original_decisions_sha256"] = _sha(original_bytes)
        diagnostic["calibration_signed_off"] = False
        diagnostic["selected_threshold"] = None
        (temp / "report.json").write_text(json.dumps(diagnostic, ensure_ascii=False,
            sort_keys=True, indent=2) + "\n", encoding="utf-8")
        for snapshot in (worksheet_snapshot, history_queue_snapshot, history_manifest_snapshot,
                         original_snapshot, queue_snapshot, manifest_snapshot):
            snapshot.unlink()
        if output_dir.exists():
            raise FileExistsError("finalized decision report is immutable")
        temp.rename(output_dir)
        return diagnostic
    except Exception:
        shutil.rmtree(temp)
        raise
