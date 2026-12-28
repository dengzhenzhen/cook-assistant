"""Produce unsigned ingredient quote suggestions for the offline App worksheet reviewer."""

import argparse
import json
from pathlib import Path

from recipe_distillation.app_quote_drafts import draft_progress


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worksheets", nargs="+", type=Path, help="Original unreviewed worksheet JSON files")
    parser.add_argument("--output", type=Path, required=True, help="New progress JSON. Existing files are protected.")
    args = parser.parse_args()
    try:
        progress = draft_progress([json.loads(path.read_bytes()) for path in sorted(args.worksheets)])
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(progress, stream, ensure_ascii=False, indent=2)
        rows = [row for record in progress["records"] for row in record["rows"]]
        print(json.dumps({"worksheets": len(progress["records"]), "fields": len(rows),
                          "suggestions": sum(bool(row["evidence_quote"]) for row in rows),
                          "training_eligible": False}))
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
