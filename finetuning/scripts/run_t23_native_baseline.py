"""Run a frozen T23 baseline with pinned local text model and actual template policy."""

import argparse
import hashlib
import json
from pathlib import Path

from recipe_distillation.evaluation import BaselineConfig, run_baseline
from recipe_distillation.native_baseline import PinnedNativeTextRunner


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--gold-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--environment", type=Path, default=Path("finetuning/environment.json"))
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        config = BaselineConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
        profile_bytes = args.profile.read_bytes()
        profile = {**json.loads(profile_bytes),
                   "profile_file_sha256": hashlib.sha256(profile_bytes).hexdigest()}
        environment = json.loads(args.environment.read_text(encoding="utf-8"))
        result = run_baseline(args.database, args.gold_dir, config, args.output_root,
                              args.version, runner_factory=lambda checked: PinnedNativeTextRunner(
                                  checked, model_dir=args.model_dir, profile=profile,
                                  environment=environment))
    except (ValueError, KeyError, OSError, ImportError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps({"version": result["version"], "case_count": result["case_count"],
                      "execution": result["execution"],
                      "manifest": str(args.output_root / args.version / "manifest.json")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
