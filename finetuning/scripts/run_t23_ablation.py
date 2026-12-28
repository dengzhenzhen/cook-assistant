"""Run T23 Qwen3.5 text-only four-arm validation or frozen-Gold evaluation."""

import argparse
import json
from pathlib import Path

from recipe_distillation.ablation_execution import VerifiedAdapterRunner, run_paired_ablation
from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.native_baseline import PinnedNativeTextRunner
from recipe_distillation.rag_routing import RoutingConfig


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=["validation", "final"], required=True)
    parser.add_argument("--variant", choices=["base", "finetuned"], required=True)
    parser.add_argument("--direct-pack", type=Path)
    parser.add_argument("--layered-pack", type=Path)
    parser.add_argument("--direct-reviews", type=Path)
    parser.add_argument("--layered-reviews", type=Path)
    parser.add_argument("--gold-dir", type=Path)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--validation-report", type=Path)
    parser.add_argument("--validation-freeze", type=Path)
    parser.add_argument("--index-dir", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--tokenizer-dir", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--environment", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--baseline-config", type=Path, required=True)
    parser.add_argument("--routing-config", type=Path, required=True)
    parser.add_argument("--direct-adapter", type=Path)
    parser.add_argument("--layered-adapter", type=Path)
    parser.add_argument("--direct-pilot-manifest", type=Path)
    parser.add_argument("--layered-pilot-manifest", type=Path)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    if args.variant == "finetuned" and not all((args.direct_adapter, args.layered_adapter,
        args.direct_pilot_manifest, args.layered_pilot_manifest)):
        parser.error("fine-tuned direct/layered routes require distinct T23 adapter manifests")
    if args.variant == "base" and any((args.direct_adapter, args.layered_adapter,
        args.direct_pilot_manifest, args.layered_pilot_manifest)):
        parser.error("base routes cannot specify an adapter")
    try:
        baseline = BaselineConfig.model_validate_json(args.baseline_config.read_text(encoding="utf-8"))
        if baseline.model != "Qwen/Qwen3.5-0.8B":
            parser.error("T23 comparison matrix requires pinned Qwen3.5-0.8B")
        routing = RoutingConfig.model_validate_json(args.routing_config.read_text(encoding="utf-8"))
        profile = json.loads(args.profile.read_text(encoding="utf-8"))
        environment = json.loads(args.environment.read_text(encoding="utf-8"))
        adapters = {"direct": (args.direct_adapter, args.direct_pilot_manifest),
                    "layered": (args.layered_adapter, args.layered_pilot_manifest)}

        def runner_factory(config, route):
            kwargs = {"model_dir": args.model_dir, "profile": profile,
                      "environment": environment}
            if args.variant == "finetuned":
                return VerifiedAdapterRunner(config, **kwargs, adapter_dir=adapters[route][0],
                                             pilot_manifest=adapters[route][1],
                                             expected_route=route)
            return PinnedNativeTextRunner(config, **kwargs)

        result = run_paired_ablation(stage=args.stage, database=args.database,
            pack_dirs={"direct": args.direct_pack, "layered": args.layered_pack}
                if args.stage == "validation" else None,
            review_files={"direct": args.direct_reviews, "layered": args.layered_reviews}
                if args.stage == "validation" else None,
            gold_dir=args.gold_dir, index_dir=args.index_dir, catalog=args.catalog,
            tokenizer_dir=args.tokenizer_dir, environment=args.environment,
            baseline=baseline, routing=routing, runner_factory=runner_factory,
            variant=args.variant, output_root=args.output_root, version=args.version,
            validation_report=args.validation_report,
            validation_freeze=args.validation_freeze, profile=profile,
            adapter_artifacts=adapters if args.variant == "finetuned" else None,
            expected_model="Qwen/Qwen3.5-0.8B")
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
