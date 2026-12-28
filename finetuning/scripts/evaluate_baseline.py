"""Run T12 paired direct/layered local baseline on frozen, reviewed Gold."""

import argparse
import json
from pathlib import Path

from recipe_distillation.evaluation import BaselineConfig, run_baseline


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--gold-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=Path("finetuning/configs/t12-baseline-v1.json"))
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        config = BaselineConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
        result = run_baseline(args.database, args.gold_dir, config, args.output_root, args.version)
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
