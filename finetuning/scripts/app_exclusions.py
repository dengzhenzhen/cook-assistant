"""Group verified App teacher receipts for leakage exclusion before split or Gold selection."""

import argparse
import json
from pathlib import Path

from recipe_distillation.app_exclusions import exclusion_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help=(
        "JSON list of objects with receipt and budget_state paths relative to this file. "
        "For repair/search add initial_receipt and initial_budget_state. For live search "
        "add search_receipt and search_budget_state. Output is grouping evidence only."))
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--proof", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = exclusion_manifest(args.inputs, args.database, args.proof)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
