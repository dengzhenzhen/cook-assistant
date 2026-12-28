"""Build a versioned, ignored T06 clean/cluster/review bundle from T05 SQLite."""

import argparse
import json
from pathlib import Path

from recipe_distillation.cleaning import NEAR_THRESHOLD, run_cleaning
from recipe_distillation.data_store import DataStore


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--threshold", type=float, default=NEAR_THRESHOLD)
    parser.add_argument("--snapshot-root", type=Path,
                        help="Also export an immutable T03 raw/clean snapshot")
    parser.add_argument("--parent-version")
    args = parser.parse_args()
    if args.parent_version and not args.snapshot_root:
        parser.error("--parent-version requires --snapshot-root")
    store = DataStore(args.database)
    try:
        result = run_cleaning(store, args.output_root, args.version, args.threshold)
        if args.snapshot_root:
            snapshot = store.export_snapshot(
                args.snapshot_root, args.version,
                {"clean_version": result["clean_version"], "threshold": args.threshold,
                 "threshold_human_calibrated": False, "training_eligible": False},
                parent_version=args.parent_version,
            )
            result["snapshot"] = str(snapshot)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
