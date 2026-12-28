"""Engineering-only pinned CPU fork smoke; never reads Gold or trains a model."""

import argparse
import hashlib
import json
from pathlib import Path

from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.native_baseline import PinnedNativeTextRunner


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--environment", type=Path, default=Path("finetuning/environment.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("engineering smoke output already exists")
    profile_bytes = args.profile.read_bytes()
    profile = {**json.loads(profile_bytes),
               "profile_file_sha256": hashlib.sha256(profile_bytes).hexdigest()}
    config = BaselineConfig(model=profile["repo"], model_revision=profile["revision"],
                            temperature=0, max_tokens=2, timeout_seconds=120, seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    environment = json.loads(args.environment.read_text(encoding="utf-8"))
    chat = [{"role": "user", "content": "只回答好。"}]
    with PinnedNativeTextRunner(config, model_dir=args.model_dir, profile=profile,
                                environment=environment) as runner:
        first = runner(chat, "direct", "self-authored-1")
        second = runner(chat, "direct", "self-authored-2")
        runner.config = config.model_copy(update={"timeout_seconds": 0.001})
        deadline = runner(chat, "direct", "self-authored-deadline")
        runner.config = config
        after = runner(chat, "direct", "self-authored-after-timeout")
        execution = runner.execution_provenance
    if (any(item.get("error") for item in (first, second, after)) or
            deadline.get("error") != "timeout"):
        parser.error("native CPU fork smoke failed or deadline was not enforced")
    result = {"status": "ENGINEERING_ONLY_NO_GOLD_OR_TRAINING", "model": config.model,
              "revision": config.model_revision, "execution": execution,
              "calls": [{"phase": phase, "error": row.get("error"),
                         "finish_reason": row.get("finish_reason"),
                         "latency_ms": row.get("latency_ms"),
                         "prompt_token_ids_sha256": (row.get("execution") or {}).get(
                             "prompt_token_ids_sha256")}
                        for phase, row in (("first", first), ("second", second),
                                           ("forced_timeout", deadline), ("after_timeout", after))]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
