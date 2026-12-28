"""Compare verified 0.6B and 0.8B target CPU/cost evidence offline."""

import argparse
import json
from pathlib import Path

from recipe_distillation.t23_capacity import compare

REQUIRED = ("strict_run", "strict_export", "strict_model", "comparison_run",
            "comparison_export", "comparison_selection", "budget", "strict_pilot",
            "comparison_pilot", "database", "rate_card", "comparison_evidence")
OPTIONAL = ("invoices", "reservation_state", "reviewed_pilot", "scenario_assumptions")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        if (not isinstance(spec, dict) or set(spec) - set(REQUIRED) - set(OPTIONAL) or
                any(not isinstance(spec.get(key), str) or not spec[key] for key in REQUIRED) or
                any(key in spec and (not isinstance(spec[key], str) or not spec[key])
                    for key in OPTIONAL)):
            raise ValueError("T23 capacity spec needs exact local evidence paths")
        if args.output.exists():
            raise FileExistsError("T23 paired capacity report already exists")
        report = compare(**{key: Path(value) for key, value in spec.items()})
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, sort_keys=True, indent=2,
                      allow_nan=False)
            handle.write("\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps({"status": report["status"], "output": str(args.output),
                      "cpu_cells": len(report["cpu_cells"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
