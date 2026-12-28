"""Audit externally supplied T10 reviews or explicitly freeze an eligible gold set."""

import argparse
import json
from pathlib import Path

from recipe_distillation.gold_review import audit, freeze


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--t06-manifest", type=Path, required=True)
    parser.add_argument("--clean-file", type=Path, required=True)
    parser.add_argument("--records", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("audit")
    freezing = commands.add_parser("freeze")
    freezing.add_argument("--output-root", type=Path, required=True)
    freezing.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        if args.command == "audit":
            report, records = audit(args.database, args.t06_manifest, args.clean_file, args.records)
            print(json.dumps({"report": report, "records": records}, ensure_ascii=False, sort_keys=True))
            return 0 if report["ready_to_freeze"] else 1
        report = freeze(args.database, args.t06_manifest, args.clean_file, args.records,
                        args.output_root, args.version)
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return 0
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
