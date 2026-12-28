"""Verify ignored public recipe originals against the tracked provenance manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("sources", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    content = args.sources.read_bytes()
    if hashlib.sha256(content).hexdigest() != manifest["dataset_sha256"]:
        parser.error("dataset SHA-256 mismatch")
    license_file = args.manifest.parent / "LICENSE"
    if hashlib.sha256(license_file.read_bytes()).hexdigest() != manifest["license_sha256"]:
        parser.error("license SHA-256 mismatch")
    rows = [json.loads(line) for line in content.decode("utf-8").splitlines() if line.strip()]
    expected = {row["source_id"]: row for row in manifest["sources"]}
    if len(rows) != manifest["records"] or len(expected) != len(rows):
        parser.error("source count mismatch")
    for row in rows:
        source_id = row["source_id"]
        record = expected.pop(source_id, None)
        if record is None or any(row[key] != record[key] for key in (
            "family_id", "url", "fetched_at", "license_basis",
        )):
            parser.error(f"provenance mismatch: {source_id}")
        raw = row["raw_text"].encode("utf-8")
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        digest = hashlib.sha256(raw).hexdigest()
        if blob != record["git_blob_sha1"] or digest != record["content_sha256"]:
            parser.error(f"content mismatch: {source_id}")
        time = datetime.fromisoformat(row["fetched_at"].replace("Z", "+00:00"))
        if time.utcoffset() != timedelta(0):
            parser.error(f"not a UTC time: {source_id}")
    if expected:
        parser.error("missing source IDs")
    print(f"verified {len(rows)} public candidate originals; training_eligible=false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
