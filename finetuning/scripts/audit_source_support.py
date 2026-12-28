"""Audit externally signed prediction-level source support; never create reviews."""

import argparse
import hashlib
import json
from pathlib import Path

from recipe_distillation.source_support import (
    audit_source_support,
    load_evaluation,
    read_reviews,
    review_queue,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluation-dir", type=Path, required=True)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--export-queue", type=Path)
    parser.add_argument("--output-report", type=Path)
    parser.add_argument("--require-complete", action="store_true")
    args = parser.parse_args()
    try:
        manifest_bytes = (args.evaluation_dir / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes)
        manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
        configurations = load_evaluation(args.evaluation_dir)
        if args.export_queue is not None:
            queue = review_queue(configurations, dataset_version=manifest["gold_version"],
                                 evaluation_manifest_sha256=manifest_sha)
            args.export_queue.parent.mkdir(parents=True, exist_ok=True)
            with args.export_queue.open("x", encoding="utf-8") as stream:
                for row in queue:
                    stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            print(json.dumps({"unreviewed_queue_count": len(queue),
                              "path": str(args.export_queue)}, ensure_ascii=False))
            return 0
        if args.reviews is None:
            raise ValueError("--reviews is required unless --export-queue is used")
        review_bytes = args.reviews.read_bytes()
        report = audit_source_support(configurations, read_reviews(args.reviews),
                                      dataset_version=manifest["gold_version"],
                                      evaluation_manifest_sha256=manifest_sha)
        if review_bytes != args.reviews.read_bytes():
            raise ValueError("source-support reviews changed during audit")
        report["evaluation_manifest_sha256"] = manifest_sha
        report["review_records_sha256"] = hashlib.sha256(review_bytes).hexdigest()
        if args.output_report is not None:
            args.output_report.parent.mkdir(parents=True, exist_ok=True)
            with args.output_report.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        if args.require_complete and not report["complete"]:
            parser.error("source-support review is incomplete; rates remain N/A")
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
