"""Compare two frozen, real T16 four-arm matrices on the same cases and RAG inputs."""

import argparse
import json
from pathlib import Path

from recipe_distillation.t23_matrix import compare_four_arm_matrices


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict-spec", type=Path, required=True)
    parser.add_argument("--comparison-spec", type=Path, required=True)
    parser.add_argument("--index-dir", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    for name in ("strict-direct-pilot", "strict-layered-pilot",
                 "comparison-direct-pilot", "comparison-layered-pilot"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("T23 comparison output version already exists")
    try:
        strict = json.loads(args.strict_spec.read_text(encoding="utf-8"))
        comparison = json.loads(args.comparison_spec.read_text(encoding="utf-8"))
        pilots = {"strict_0_6b": {"direct": args.strict_direct_pilot,
                                   "layered": args.strict_layered_pilot},
                  "comparison_0_8b": {"direct": args.comparison_direct_pilot,
                                        "layered": args.comparison_layered_pilot}}
        report = compare_four_arm_matrices(strict, comparison, args.index_dir,
                                           approval_path=args.approval, pilot_paths=pilots)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, sort_keys=True, indent=2)
        handle.write("\n")
    print(json.dumps({"status": report["status"], "winner": report["winner"],
                      "paired_arm_rows": report["paired_arm_rows"],
                      "comparable_arm_rows": report["comparable_arm_rows"],
                      "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
