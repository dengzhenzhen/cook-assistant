"""Guarded T17 merge, F16 conversion, Q8/Q5/Q4 quantization and stage comparison."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.source_support import load_evaluation, review_queue
from recipe_distillation.t17_export import convert_f16, merge, preflight, quantize
from recipe_distillation.t17_regression import PAIRS, compare_stages
from recipe_distillation.t17_stage_run import STAGES, run_stage

PATH_KEYS = ("environment", "model_dir", "adapter_dir", "pilot_manifest",
             "final_matrix", "final_assessment", "validation_freeze", "selection", "final_spec",
             "gold_dir", "llama_cpp", "quantizer", "license_file")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("preflight", "merge", "convert", "quantize"):
        item = sub.add_parser(action)
        item.add_argument("--config", type=Path, required=action in {"preflight", "merge"})
        if action == "merge":
            item.add_argument("--output-root", type=Path, required=True)
            item.add_argument("--version", required=True)
        if action in {"convert", "quantize"}:
            item.add_argument("--export-dir", type=Path, required=True)
            item.add_argument("--quality-report", type=Path, required=True)
            item.add_argument("--approval", type=Path, required=True)
            item.add_argument("--timeout", type=int, default=3600)
        if action == "convert":
            item.add_argument("--python", type=Path, default=Path(sys.executable))
            item.add_argument("--llama-cpp", type=Path, required=True)
        if action == "quantize":
            item.add_argument("--quantizer", type=Path, required=True)
    compare = sub.add_parser("compare")
    stage_run = sub.add_parser("run-stage")
    stage_run.add_argument("--stage", choices=sorted(STAGES), required=True)
    for name in ("database", "gold_dir", "export_dir", "model_dir", "environment", "baseline_config",
                 "output_root"):
        stage_run.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    stage_run.add_argument("--server", type=Path)
    stage_run.add_argument("--version", required=True)
    compare.add_argument("--stage-pair", choices=sorted(PAIRS), required=True)
    compare.add_argument("--left", type=Path, required=True)
    compare.add_argument("--right", type=Path, required=True)
    compare.add_argument("--left-reviews", type=Path)
    compare.add_argument("--right-reviews", type=Path)
    compare.add_argument("--gold-dir", type=Path, required=True)
    compare.add_argument("--export-dir", type=Path, required=True)
    compare.add_argument("--output", type=Path, required=True)
    review = sub.add_parser("review-template")
    review.add_argument("--stage-dir", type=Path, required=True)
    review.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action in {"preflight", "merge"}:
            raw = json.loads(args.config.read_text(encoding="utf-8"))
            if set(raw) != set(PATH_KEYS) or any(not isinstance(raw[key], str) or not raw[key]
                                                for key in PATH_KEYS):
                raise ValueError("T17 config must contain exactly the required local paths")
            paths = {key: Path(raw[key]) for key in PATH_KEYS}
            result = preflight(**paths) if args.action == "preflight" else merge(
                paths=paths, output_root=args.output_root, version=args.version)
        elif args.action in {"convert", "quantize"}:
            if not 0 < args.timeout <= 86400:
                raise ValueError("T17 command timeout must be in 1..86400 seconds")
            common = {"directory": args.export_dir, "quality_report": args.quality_report,
                      "approval": args.approval, "timeout": args.timeout}
            result = (convert_f16(**common, python=args.python, llama_cpp=args.llama_cpp)
                      if args.action == "convert" else quantize(
                          **common, quantizer=args.quantizer))
        elif args.action == "run-stage":
            baseline = BaselineConfig.model_validate(json.loads(args.baseline_config.read_text(
                encoding="utf-8")))
            result = run_stage(stage=args.stage, database=args.database, gold_dir=args.gold_dir,
                export_dir=args.export_dir, model_dir=args.model_dir, baseline=baseline,
                environment=args.environment,
                server=args.server, output_root=args.output_root, version=args.version)
        elif args.action == "review-template":
            if args.output.exists():
                raise FileExistsError("T17 review worksheet already exists")
            stage_manifest = json.loads((args.stage_dir / "manifest.json").read_text(
                encoding="utf-8"))
            if stage_manifest.get("t17_execution", {}).get("evidence_scope") != "REAL_LOCAL_EXECUTION":
                raise ValueError("T17 human review requires an actual local stage run")
            rows = load_evaluation(args.stage_dir)
            records = review_queue(rows, dataset_version=stage_manifest["gold_version"],
                evaluation_manifest_sha256=hashlib.sha256(
                    (args.stage_dir / "manifest.json").read_bytes()).hexdigest())
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as stream:
                for record in records:
                    stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            result = {"status": "UNREVIEWED_TEMPLATE", "records": len(records),
                      "output": str(args.output)}
        else:
            if args.output.exists():
                raise FileExistsError("T17 report version already exists")
            result = compare_stages(stage_pair=args.stage_pair, left_dir=args.left,
                right_dir=args.right, left_reviews=args.left_reviews,
                right_reviews=args.right_reviews, gold_dir=args.gold_dir,
                export_dir=args.export_dir)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False, sort_keys=True, indent=2)
                stream.write("\n")
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError,
            subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
