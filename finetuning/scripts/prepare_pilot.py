"""Validate T15 paired packs, baseline, budget and token loss mask without training."""

import argparse
import json
from pathlib import Path

from recipe_distillation.pilot_training import PilotConfig, preflight


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--direct-pack", type=Path, required=True)
    parser.add_argument("--layered-pack", type=Path, required=True)
    parser.add_argument("--gold-dir", type=Path, required=True)
    parser.add_argument("--baseline-dir", type=Path, required=True)
    parser.add_argument("--budget", type=Path, required=True)
    parser.add_argument("--tokenizer-dir", type=Path, default=Path("finetuning/models/qwen3-0.6b"))
    parser.add_argument("--environment", type=Path, default=Path("finetuning/environment.json"))
    parser.add_argument("--config", type=Path, default=Path("finetuning/configs/t15-pilot-v1.json"))
    args = parser.parse_args()
    try:
        config = PilotConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
        report = preflight({"direct": args.direct_pack, "layered": args.layered_pack},
                           args.gold_dir, args.baseline_dir, args.tokenizer_dir,
                           args.environment, args.budget, config)
    except (ValueError, KeyError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
