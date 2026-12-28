"""Compare two frozen T12 baselines only after T23 text-path and audit gates."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from recipe_distillation.model_comparison import compare_frozen


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-dir", type=Path, required=True)
    parser.add_argument("--strict-baseline", type=Path, required=True)
    parser.add_argument("--comparison-baseline", type=Path, required=True)
    parser.add_argument("--strict-tokenizer", type=Path, required=True)
    parser.add_argument("--comparison-tokenizer", type=Path, required=True)
    parser.add_argument("--strict-reviews", type=Path, required=True)
    parser.add_argument("--comparison-reviews", type=Path, required=True)
    parser.add_argument("--strict-profile", type=Path, default=Path(
        "finetuning/configs/t23-qwen3-0.6b-profile.json"))
    parser.add_argument("--comparison-profile", type=Path, default=Path(
        "finetuning/configs/t23-qwen3.5-0.8b-profile.json"))
    parser.add_argument("--comparison-smoke", type=Path, default=Path(
        "finetuning/reports/t23-engineering-smoke.json"))
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", args.version):
        parser.error("invalid T23 comparison version")
    target = args.output_root / args.version
    if target.exists():
        parser.error("T23 comparison version already exists")
    try:
        strict_bytes = args.strict_profile.read_bytes()
        comparison_bytes = args.comparison_profile.read_bytes()
        report = compare_frozen(args.gold_dir,
            {"strict_0_6b": args.strict_baseline, "comparison_0_8b": args.comparison_baseline},
            {"strict_0_6b": {**json.loads(strict_bytes),
                 "profile_file_sha256": hashlib.sha256(strict_bytes).hexdigest()},
             "comparison_0_8b": {**json.loads(comparison_bytes),
                 "profile_file_sha256": hashlib.sha256(comparison_bytes).hexdigest()}},
            {"strict_0_6b": args.strict_tokenizer, "comparison_0_8b": args.comparison_tokenizer},
            {"strict_0_6b": args.strict_reviews, "comparison_0_8b": args.comparison_reviews},
            args.comparison_smoke)
    except (ValueError, KeyError, OSError, ImportError) as error:
        parser.error(str(error))
    args.output_root.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    (target / "comparison.json").write_text(json.dumps(report, ensure_ascii=False,
                                                 sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"version": args.version, "case_count": report["case_count"],
                      "winner": None, "report": str(target / "comparison.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
