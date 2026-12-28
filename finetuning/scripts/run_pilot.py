"""Run a pinned T15 LoRA pilot only after real T10/T11/T12 and budget gates."""

import argparse
import json
from pathlib import Path

from recipe_distillation.pilot_runner import TinySmokeConfig, run_pilot
from recipe_distillation.pilot_training import PilotConfig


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
    parser.add_argument("--route", choices=("direct", "layered"), required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--resume-checkpoint", type=Path)
    parser.add_argument("--tiny-smoke-config", type=Path,
                        help="Run a separately marked 1-2 step engineering smoke after full preflight")
    parser.add_argument("--prior-smoke-manifest", type=Path,
                        help="Required bound real tiny-smoke result before a full pilot")
    args = parser.parse_args()
    try:
        config = PilotConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
        smoke = (TinySmokeConfig.model_validate_json(args.tiny_smoke_config.read_text(
            encoding="utf-8")) if args.tiny_smoke_config else None)
        report = run_pilot(pack_dirs={"direct": args.direct_pack, "layered": args.layered_pack},
                           gold_dir=args.gold_dir, baseline_dir=args.baseline_dir,
                           tokenizer_dir=args.tokenizer_dir, environment=args.environment,
                           budget_file=args.budget, config=config, route=args.route,
                           output_root=args.output_root, version=args.version,
                           resume_dir=args.resume_checkpoint, smoke=smoke,
                           prior_smoke_manifest=args.prior_smoke_manifest)
    except (ValueError, KeyError, OSError, ImportError) as error:
        parser.error(str(error))
    print(json.dumps({"version": args.version, "route": args.route,
                      "manifest": str(args.output_root / args.version /
                                      ("pilot-smoke-manifest.json" if smoke else
                                       "pilot-run-manifest.json")),
                      "execution_scope": report["execution_scope"],
                      "real_model_training": report["real_model_training"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
