"""Prepare an unsigned 124-pair T06 calibration cohort from pinned local artifacts."""

import argparse
import json
from pathlib import Path

from recipe_distillation.versioned_calibration import prepare


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("original_database", "original_manifest", "original_provenance",
                 "original_clean", "original_queue", "history_manifest", "history_queue",
                 "history_worksheet", "current_sources", "current_manifest", "output_dir"):
        parser.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    args = parser.parse_args()
    try:
        result = prepare(**vars(args))
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
