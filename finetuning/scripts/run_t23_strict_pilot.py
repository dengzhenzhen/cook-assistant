"""Run the strict Qwen3 pilot under the same T23 two-model route approval."""

import argparse
import json
from pathlib import Path

from recipe_distillation.pilot_runner import TinySmokeConfig
from recipe_distillation.pilot_training import PilotConfig
from recipe_distillation.t23_pilot import run_t23_strict_pilot


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("direct-pack", "layered-pack", "gold-dir", "strict-baseline",
                 "comparison-baseline", "comparison-model-dir", "strict-tokenizer",
                 "strict-environment", "strict-profile", "comparison-profile",
                 "strict-reviews", "comparison-reviews", "comparison-smoke",
                 "t15-budget", "comparison-budget", "strict-config", "config",
                 "output-root"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--route", choices=("direct", "layered"), required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--resume-checkpoint", type=Path)
    parser.add_argument("--tiny-smoke-config", type=Path)
    parser.add_argument("--prior-smoke-manifest", type=Path)
    args = parser.parse_args()
    try:
        strict_config = PilotConfig.model_validate_json(args.strict_config.read_text())
        config = PilotConfig.model_validate_json(args.config.read_text())
        if config.model_dump() != strict_config.model_dump():
            parser.error("T23 paired pilots require the same frozen first-pilot configuration")
        smoke = (TinySmokeConfig.model_validate_json(args.tiny_smoke_config.read_text())
                 if args.tiny_smoke_config else None)
        report = run_t23_strict_pilot(
            pack_dirs={"direct": args.direct_pack, "layered": args.layered_pack},
            gold_dir=args.gold_dir, strict_baseline_dir=args.strict_baseline,
            comparison_baseline_dir=args.comparison_baseline,
            comparison_model_dir=args.comparison_model_dir,
            comparison_profile_path=args.comparison_profile,
            strict_profile_path=args.strict_profile,
            strict_tokenizer_dir=args.strict_tokenizer,
            strict_environment=args.strict_environment,
            t15_budget=args.t15_budget, comparison_budget=args.comparison_budget,
            config=config,
            strict_reviews=args.strict_reviews,
            comparison_reviews=args.comparison_reviews,
            comparison_smoke=args.comparison_smoke,
            route=args.route, output_root=args.output_root, version=args.version,
            resume_dir=args.resume_checkpoint, smoke=smoke,
            prior_smoke_manifest=args.prior_smoke_manifest)
    except (ValueError, KeyError, OSError, ImportError) as error:
        parser.error(str(error))
    print(json.dumps({"route": args.route, "version": args.version,
                      "execution_scope": report["execution_scope"],
                      "real_model_training": report["real_model_training"],
                      "manifest": str(args.output_root / args.version /
                                      ("pilot-smoke-manifest.json" if smoke else
                                       "pilot-run-manifest.json"))}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
