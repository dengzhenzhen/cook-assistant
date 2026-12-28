"""Prepare unreviewed LIVE evidence for T10. Never create reviews or Gold records."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from recipe_distillation.data_store import _json
from recipe_distillation.gold_review import SourceRef, _live_attempt_matches
from recipe_distillation.semantic_validation import validate_candidate


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def clean_index(clean_file, manifest):
    clean = clean_file.read_bytes()
    expected = manifest["files"]["clean.jsonl"]
    if sha(clean) != expected["sha256"]:
        raise ValueError("T06 artifact hash mismatch")
    index = {}
    for line in clean.splitlines():
        row = json.loads(line)
        key = row["source_id"], row["source_version"]
        if (
            key in index
            or sha(row["clean_text"].encode()) != row["clean_hash"]
            or not row["family_id"].strip()
        ):
            raise ValueError("Duplicate or invalid T06 source")
        index[key] = row
    if len(index) != expected["count"]:
        raise ValueError("T06 count mismatch")
    return index


def verify(conn, task, clean):
    key = task["source_id"], task["source_version"]
    source = conn.execute("SELECT * FROM sources WHERE source_id=? AND version=?", key).fetchone()
    if not source or key not in clean:
        raise ValueError("Missing T03 or T06 source")
    c = clean[key]
    raw = source["raw_text"]
    digest = sha(raw.encode())
    if (
        digest != source["content_hash"]
        or digest != c["raw_hash"]
        or source["family_id"] != c["original_family_id"]
        or source["url"] != c["url"]
        or "self-authored" in source["license_basis"].lower()
    ):
        raise ValueError("T03 provenance mismatch")
    task_id = task["task_id"]
    if task_id != sha(_json([*key, task["mode"], task["pipeline_version"]]).encode())[:32]:
        raise ValueError("Task ID mismatch")
    stages = {
        r["layer"]: json.loads(r["payload_json"])
        for r in conn.execute(
            "SELECT layer,payload_json FROM stages WHERE task_id=? AND status='succeeded'",
            (task_id,),
        )
    }
    if (
        stages.get("raw", {}).get("text") != raw
        or stages.get("clean", {}).get("text") != c["clean_text"]
    ):
        raise ValueError("Source stage mismatch")
    payload = stages["labeled"]
    label = payload["label"]
    ref = SourceRef(
        source_id=key[0],
        source_version=key[1],
        raw_hash=digest,
        clean_hash=c["clean_hash"],
        family_id=c["family_id"],
        mode=task["mode"],
    )
    expected = dict(
        source_id=key[0],
        source_version=key[1],
        raw_hash=digest,
        clean_hash=c["clean_hash"],
        provider_mode="LIVE",
        candidate_version="t08-1.0",
        model=payload["teacher_model"],
        prompt_version=payload["prompt_version"],
    )
    if not all(label.get(k) == v for k, v in expected.items()) or not _live_attempt_matches(
        conn, task_id, ref, label
    ):
        raise ValueError("Unverified LIVE candidate")
    return dict(
        source_id=key[0],
        source_version=key[1],
        family_id=c["family_id"],
        url=source["url"],
        raw_hash=digest,
        raw_text=raw,
        clean_hash=c["clean_hash"],
        clean_text=c["clean_text"],
    ), dict(
        task_id=task_id,
        mode=task["mode"],
        pipeline_version=task["pipeline_version"],
        payload=payload,
        t09=validate_candidate(raw, label),
    )


def prepare(databases, clean_file, t06_manifest):
    manifest = t06_manifest.read_bytes()
    clean = clean_index(clean_file, json.loads(manifest))
    groups = {}
    paths = list(dict.fromkeys(path.resolve(strict=True) for path in databases))
    for path in paths:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            for task in conn.execute("""SELECT t.* FROM tasks t JOIN stages s ON t.task_id=s.task_id
                WHERE t.pipeline_version LIKE 't08-%' AND s.layer='labeled' AND s.status='succeeded'
                ORDER BY t.task_id"""):
                source, candidate = verify(conn, task, clean)
                key = source["source_id"], source["source_version"]
                group = groups.setdefault(key, dict(source=source, candidates=[], quarantine=[]))
                if group["source"] != source:
                    raise ValueError("Conflicting source across databases")
                bucket = (
                    "quarantine" if candidate["t09"]["status"] == "label_invalid" else "candidates"
                )
                group[bucket].append(dict(database=str(path), **candidate))
    rows = [groups[k] for k in sorted(groups)]
    return dict(
        scope="unreviewed_candidates_only",
        training_eligible=False,
        t06_manifest_sha256=sha(manifest),
        databases=list(map(str, paths)),
        source_count=len(rows),
        reviewable_sources=sum(bool(g["candidates"]) for g in rows),
        reviewable_candidates=sum(len(g["candidates"]) for g in rows),
        quarantined_candidates=sum(len(g["quarantine"]) for g in rows),
        sources=rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True, action="extend", nargs="+")
    for flag in ("clean-file", "t06-manifest", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    result = prepare(args.database, args.clean_file, args.t06_manifest)
    text = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
    with args.output.open("x", encoding="utf8") as out:
        out.write(text + "\n")
    print(json.dumps({k: v for k, v in result.items() if isinstance(v, int)}))
