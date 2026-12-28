"""Build T11 versioned train/validation/test/challenge artifacts after all review gates."""

import argparse
import json
from pathlib import Path

from recipe_distillation.split_pack import PackConfig, pack


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--t06-manifest", type=Path, required=True)
    parser.add_argument("--clean-file", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, required=True)
    parser.add_argument("--gold-dir", type=Path, required=True)
    parser.add_argument("--calibration-proof", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=Path("finetuning/catalog/seeds.csv"))
    parser.add_argument("--tokenizer-dir", type=Path, required=True)
    parser.add_argument("--environment", type=Path, default=Path("finetuning/environment.json"))
    parser.add_argument("--config", type=Path, default=Path("finetuning/configs/t11-pack-v1.json"))
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        config = PackConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
        result = pack(args.database, args.t06_manifest, args.clean_file, args.reviews,
                      args.gold_dir, args.calibration_proof, args.catalog,
                      args.tokenizer_dir, args.environment, args.output_root, args.version, config)
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
