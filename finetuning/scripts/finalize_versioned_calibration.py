"""Assemble unsigned T06 versioned decisions and a diagnostic report."""

import argparse
import json
from pathlib import Path

from recipe_distillation.finalize_versioned_calibration import finalize


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("prepared_dir", "original_manifest", "original_clean", "original_queue",
                 "original_decisions", "history_manifest", "history_queue",
                 "history_worksheet", "output_dir"):
        parser.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    args = parser.parse_args()
    try:
        result = finalize(**vars(args))
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"status": result["status"],
                      "reviewed_pair_count": result["reviewed_pair_count"],
                      "history_unreviewed_pair_count": result["history_unreviewed_pair_count"],
                      "calibration_signed_off": False}, sort_keys=True))


if __name__ == "__main__":
    main()
