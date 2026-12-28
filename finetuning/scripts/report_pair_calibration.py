"""Show T06 reviewed-pair threshold tradeoffs without creating human signoff."""

import argparse
import json
from pathlib import Path

from recipe_distillation.calibration import report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--decisions", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = report(args.queue, args.decisions, args.manifest)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, sort_keys=True, indent=2,
                      allow_nan=False)
            stream.write("\n")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(str(error))
    print(json.dumps({"status": result["status"], "reviewed": result[
        "original_threshold_counts"]["reviewed_pair_count"], "output": str(args.output)},
        ensure_ascii=False))


if __name__ == "__main__":
    main()
