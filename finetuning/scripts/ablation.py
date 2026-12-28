"""Verify four recorded T16 runs, freeze validation choice, or assess final Gold."""

import argparse
import json
from pathlib import Path

from recipe_distillation.ablation import assess_final, compare, freeze_validation


def _write_new(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, sort_keys=True, indent=2)
        output.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    matrix = commands.add_parser("matrix")
    matrix.add_argument("--spec", type=Path, required=True)
    matrix.add_argument("--output", type=Path, required=True)
    select = commands.add_parser("freeze-validation")
    select.add_argument("--report", type=Path, required=True)
    select.add_argument("--candidate", required=True)
    select.add_argument("--reason", required=True)
    select.add_argument("--output", type=Path, required=True)
    final = commands.add_parser("assess-final")
    final.add_argument("--report", type=Path, required=True)
    final.add_argument("--freeze", type=Path, required=True)
    final.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("T16 output version exists; choose a new path")
    try:
        if args.command == "matrix":
            result = compare(json.loads(args.spec.read_text(encoding="utf-8")))
        elif args.command == "freeze-validation":
            result = freeze_validation(json.loads(args.report.read_text(encoding="utf-8")),
                                       args.candidate, args.reason)
        else:
            result = assess_final(json.loads(args.report.read_text(encoding="utf-8")),
                                  json.loads(args.freeze.read_text(encoding="utf-8")))
        _write_new(args.output, result)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"output": str(args.output), "status": result.get("status", "FROZEN"),
                      "winner": result.get("winner")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
