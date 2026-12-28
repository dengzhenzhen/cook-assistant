"""Write a versioned T09 semantic review and quarantine queue from T08 candidates."""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from recipe_distillation.semantic_validation import RULE_VERSION, validate_candidate


def _invalid(code: str) -> dict:
    return {"rule_version": RULE_VERSION, "status": "label_invalid", "destination": "quarantine",
            "feasibility": "not_checked", "issues": [{"code": code, "field_path": "candidate",
                                                   "evidence": []}], "training_eligible": False}


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def run(database: Path, output_root: Path, version: str) -> dict:
    if not database.is_file():
        raise ValueError("T03 database does not exist")
    if not version or any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
                          for char in version):
        raise ValueError("invalid queue version")
    connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        records = []
        for row in connection.execute("""
            SELECT t.task_id,s.source_id,s.version,s.content_hash,s.raw_text,
                   g.payload_json,c.payload_json AS clean_payload
            FROM tasks t JOIN sources s ON s.source_id=t.source_id AND s.version=t.source_version
            JOIN stages g ON g.task_id=t.task_id AND g.layer='labeled' AND g.status='succeeded'
            LEFT JOIN stages c ON c.task_id=t.task_id AND c.layer='clean' AND c.status='succeeded'
            WHERE t.pipeline_version LIKE 't08-%' ORDER BY t.task_id
        """):
            try:
                payload = json.loads(row["payload_json"])
                candidate = payload.get("label") if isinstance(payload, dict) else None
            except (TypeError, ValueError):
                candidate = None
            if not isinstance(candidate, dict):
                result = _invalid("candidate_format_invalid")
                candidate = {}
            elif candidate.get("candidate_version") != "t08-1.0":
                result = _invalid("candidate_version_unsupported")
            else:
                try:
                    clean_hash = (hashlib.sha256(json.loads(row["clean_payload"])["text"].encode()).hexdigest()
                                  if row["clean_payload"] else None)
                except (TypeError, ValueError, KeyError):
                    clean_hash = None
                if (candidate.get("source_id") != row["source_id"] or
                        candidate.get("source_version") != row["version"] or
                        candidate.get("raw_hash") != row["content_hash"] or
                        candidate.get("clean_hash") != clean_hash):
                    result = _invalid("candidate_source_mismatch")
                else:
                    result = validate_candidate(row["raw_text"], candidate)
            records.append({"task_id": row["task_id"], "source_id": row["source_id"],
                            "source_version": row["version"], "provider_mode":
                            candidate.get("provider_mode"), **result})
    finally:
        connection.close()
    output_root.mkdir(parents=True, exist_ok=True)
    target = output_root / version
    target.mkdir()
    _write_jsonl(target / "decisions.jsonl", records)
    _write_jsonl(target / "quarantine.jsonl",
                 [row for row in records if row["destination"] == "quarantine"])
    report = {"rule_version": RULE_VERSION, "version": version,
              "candidate_count": len(records),
              "status_counts": dict(sorted(Counter(row["status"] for row in records).items())),
              "feasibility_counts": dict(sorted(Counter(row["feasibility"] for row in records).items())),
              "error_code_counts": dict(sorted(Counter(
                  issue["code"] for row in records for issue in row["issues"]).items())),
              "false_rejections": "NOT_MEASURED_REQUIRES_HUMAN_REVIEW",
              "training_eligible": False}
    (target / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.database, args.output_root, args.version), ensure_ascii=False,
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
