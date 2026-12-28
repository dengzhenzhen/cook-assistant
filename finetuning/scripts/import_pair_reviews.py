"""Convert completed T06 worksheet rows to decisions bound to the original queue."""

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path

IDENTITY_FIELDS = (
    "left", "right", "left_source_id", "right_source_id",
    "left_version", "right_version",
)


def import_reviews(queue: Path, worksheet: Path, output: Path) -> int:
    pairs = {}
    for line in queue.read_text(encoding="utf-8").splitlines():
        pair = json.loads(line)
        key = (pair["left"], pair["right"])
        if key in pairs:
            raise ValueError("duplicate pair in the original queue")
        pairs[key] = pair

    decisions = []
    seen = set()
    with worksheet.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = (row["left"], row["right"])
            if key not in pairs or key in seen:
                raise ValueError(f"unknown or duplicate worksheet pair: {key}")
            seen.add(key)
            pair = pairs[key]
            if any(row[field] != str(pair[field]) for field in IDENTITY_FIELDS):
                raise ValueError(f"worksheet source identity changed: {key}")
            label = row["human_label"].strip()
            if not label:
                continue
            reviewer = row["reviewer_id"].strip()
            reviewed_at = row["reviewed_at"].strip()
            if label not in {"same", "different"} or not reviewer:
                raise ValueError(f"invalid decision or missing reviewer: {key}")
            if datetime.fromisoformat(reviewed_at.replace("Z", "+00:00")).utcoffset() is None:
                raise ValueError(f"review timestamp needs a timezone: {key}")
            decisions.append({
                **{field: pair[field] for field in IDENTITY_FIELDS},
                "human_label": label,
                "human_reviewed": True,
                "reviewer_id": reviewer,
                "reviewed_at": reviewed_at,
            })

    if not decisions:
        raise ValueError("the worksheet contains no completed decisions")
    with output.open("x", encoding="utf-8") as stream:
        for decision in decisions:
            stream.write(json.dumps(decision, ensure_ascii=False, sort_keys=True) + "\n")
    return len(decisions)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--worksheet", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        count = import_reviews(args.queue, args.worksheet, args.output)
    except (KeyError, OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Wrote {count} completed decisions")


if __name__ == "__main__":
    main()
