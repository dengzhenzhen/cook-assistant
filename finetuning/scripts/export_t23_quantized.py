"""Guarded Qwen3.5 text-only export; real training and Gold evidence are mandatory."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.source_support import load_evaluation, review_queue
from recipe_distillation.t17_regression import PAIRS
from recipe_distillation.t23_export import convert_f16, merge, preflight, quantize
from recipe_distillation.t23_regression import compare_stages
from recipe_distillation.t23_stage_run import STAGES, run_stage

PATHS = ("model_dir", "profile_path", "adapter_dir", "pilot_manifest", "gold_dir",
         "strict_spec", "comparison_spec", "matrix_report", "index_dir",
         "approval_path", "selection_path", "environment", "llama_cpp", "quantizer",
         "validation_spec", "validation_report", "validation_freeze", "final_assessment")
MODELS = ("strict_0_6b", "comparison_0_8b")
ROUTES = ("direct", "layered")


def _paths(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if set(value) != set(PATHS) | {"pilot_paths"} or any(
            not isinstance(value[name], str) or not value[name] for name in PATHS):
        raise ValueError("T23 export config needs exact local evidence paths")
    pilots = value["pilot_paths"]
    if (not isinstance(pilots, dict) or set(pilots) != set(MODELS) or
            any(not isinstance(pilots[model], dict) or set(pilots[model]) != set(ROUTES) or
                any(not isinstance(pilots[model][route], str) or not pilots[model][route]
                    for route in ROUTES) for model in MODELS)):
        raise ValueError("T23 export requires four route-specific pilot manifest paths")
    return {**{name: Path(value[name]) for name in PATHS},
            "pilot_paths": {model: {route: Path(pilots[model][route])
                                    for route in ROUTES} for model in MODELS}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("preflight", "merge"):
        command = sub.add_parser(action)
        command.add_argument("--config", type=Path, required=True)
        if action == "merge":
            command.add_argument("--output-root", type=Path, required=True)
            command.add_argument("--version", required=True)
    for action in ("convert", "quantize"):
        command = sub.add_parser(action)
        command.add_argument("--export-dir", type=Path, required=True)
        command.add_argument("--quality-report", type=Path, required=True)
        command.add_argument("--approval", type=Path, required=True)
        command.add_argument("--timeout", type=int, default=3600)
        if action == "convert":
            command.add_argument("--python", type=Path, default=Path(sys.executable))
            command.add_argument("--llama-cpp", type=Path, required=True)
        else:
            command.add_argument("--quantizer", type=Path, required=True)
    stage_run = sub.add_parser("run-stage")
    stage_run.add_argument("--stage", choices=sorted(STAGES), required=True)
    for name in ("database", "gold_dir", "export_dir", "model_dir", "profile_path",
                 "baseline_config", "output_root"):
        stage_run.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    stage_run.add_argument("--server", type=Path)
    stage_run.add_argument("--version", required=True)
    compare = sub.add_parser("compare")
    compare.add_argument("--stage-pair", choices=sorted(PAIRS), required=True)
    for name in ("left", "right", "gold_dir", "export_dir", "output"):
        compare.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    compare.add_argument("--left-reviews", type=Path)
    compare.add_argument("--right-reviews", type=Path)
    worksheet = sub.add_parser("review-template")
    worksheet.add_argument("--stage-dir", type=Path, required=True)
    worksheet.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action in {"preflight", "merge"}:
            paths = _paths(args.config)
            result = preflight(**paths) if args.action == "preflight" else merge(
                paths=paths, output_root=args.output_root, version=args.version)
        elif args.action in {"convert", "quantize"}:
            if not 0 < args.timeout <= 86400:
                raise ValueError("T23 conversion timeout must be in 1..86400 seconds")
            common = {"directory": args.export_dir, "quality_report": args.quality_report,
                      "approval": args.approval, "timeout": args.timeout}
            result = convert_f16(**common, python=args.python, llama_cpp=args.llama_cpp) if (
                args.action == "convert") else quantize(**common, quantizer=args.quantizer)
        elif args.action == "run-stage":
            baseline = BaselineConfig.model_validate_json(args.baseline_config.read_text())
            result = run_stage(stage=args.stage, database=args.database, gold_dir=args.gold_dir,
                export_dir=args.export_dir, model_dir=args.model_dir,
                profile_path=args.profile_path, baseline=baseline, server=args.server,
                output_root=args.output_root, version=args.version)
        elif args.action == "compare":
            if args.output.exists():
                raise FileExistsError("T23 comparison report version exists")
            result = compare_stages(stage_pair=args.stage_pair, left_dir=args.left,
                right_dir=args.right, left_reviews=args.left_reviews,
                right_reviews=args.right_reviews, gold_dir=args.gold_dir,
                export_dir=args.export_dir)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False, sort_keys=True, indent=2)
                stream.write("\n")
        else:
            if args.output.exists():
                raise FileExistsError("T23 review worksheet exists")
            manifest_path = args.stage_dir / "manifest.json"
            manifest = json.loads(manifest_path.read_text())
            if manifest.get("t23_execution", {}).get("evidence_scope") != "REAL_LOCAL_EXECUTION":
                raise ValueError("T23 human review requires actual local stage inference")
            records = review_queue(load_evaluation(args.stage_dir),
                dataset_version=manifest["gold_version"],
                evaluation_manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest())
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as stream:
                for record in records:
                    stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            result = {"status": "UNREVIEWED_TEMPLATE", "records": len(records),
                      "output": str(args.output)}
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError,
            subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
