"""Run paired base and reviewed-RAG local baselines on frozen T10 Gold."""

import argparse
import json
from pathlib import Path

from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.rag_routing import RoutingConfig, run_rag_baseline


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--gold-dir", type=Path, required=True)
    parser.add_argument("--index-dir", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=Path("finetuning/catalog/seeds.csv"))
    parser.add_argument("--tokenizer-dir", type=Path, required=True)
    parser.add_argument("--environment", type=Path, default=Path("finetuning/environment.json"))
    parser.add_argument("--baseline-config", type=Path,
                        default=Path("finetuning/configs/t12-baseline-v1.json"))
    parser.add_argument("--routing-config", type=Path,
                        default=Path("finetuning/configs/t14-routing-v1.json"))
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        baseline = BaselineConfig.model_validate_json(args.baseline_config.read_text(encoding="utf-8"))
        routing = RoutingConfig.model_validate_json(args.routing_config.read_text(encoding="utf-8"))
        result = run_rag_baseline(args.database, args.gold_dir, args.index_dir, args.catalog,
                                  args.tokenizer_dir, args.environment, baseline, routing,
                                  args.output_root, args.version)
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
