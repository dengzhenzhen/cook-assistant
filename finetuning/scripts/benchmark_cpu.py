"""Run or replay a pinned local T18 CPU benchmark; never infer release eligibility."""

import argparse
import json
import subprocess
from pathlib import Path

from pydantic import ValidationError

from recipe_distillation.t18_benchmark import (
    BENCHMARK_VERSION,
    BenchmarkConfig,
    _file_sha,
    preflight,
    run,
)
from recipe_distillation.t18_measure import MEASUREMENT_VERSION, summarize_records
from recipe_distillation.t18_rag import RAG_VERSION, run_rag


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("preflight", "run"):
        item = sub.add_parser(action)
        item.add_argument("--config", type=Path, required=True)
        if action == "run":
            item.add_argument("--output-root", type=Path, required=True)
            item.add_argument("--version", required=True)
    replay = sub.add_parser("replay")
    replay.add_argument("--run-dir", type=Path, required=True)
    rag = sub.add_parser("rag")
    for name in ("index_dir", "catalog", "workload", "queries_file", "output_root"):
        rag.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    rag.add_argument("--version", required=True)
    rag.add_argument("--trials-per-case", type=int, default=30)
    try:
        args = parser.parse_args()
        if args.action == "replay":
            manifest = json.loads((args.run_dir / "manifest.json").read_text(encoding="utf-8"))
            if manifest.get("benchmark_version") == BENCHMARK_VERSION:
                code = {"measure": _file_sha(Path(__file__).resolve().parents[1] /
                    "src/recipe_distillation/t18_measure.py"),
                    "benchmark": _file_sha(Path(__file__).resolve().parents[1] /
                    "src/recipe_distillation/t18_benchmark.py")}
            elif manifest.get("rag_version") == RAG_VERSION:
                code = {"measure": _file_sha(Path(__file__).resolve().parents[1] /
                    "src/recipe_distillation/t18_measure.py"),
                    "rag": _file_sha(Path(__file__).resolve().parents[1] /
                    "src/recipe_distillation/t18_rag.py")}
            else:
                raise ValueError("T18 report version mismatch; historical receipts need their original rules")
            if (manifest.get("summary", {}).get("measurement_version") !=
                    MEASUREMENT_VERSION or manifest.get("measurement_code_sha256") != code):
                raise ValueError("T18 replay rules version or code fingerprint mismatch")
            path = args.run_dir / "raw.jsonl"
            if _file_sha(path) != manifest["files"]["raw.jsonl"]["sha256"]:
                raise ValueError("T18 raw measurement SHA differs from immutable manifest")
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                    if line]
            if len(rows) != manifest["files"]["raw.jsonl"]["count"]:
                raise ValueError("T18 raw measurement count differs from manifest")
            summary = summarize_records(rows)
            if summary != manifest["summary"]:
                raise ValueError("T18 replay differs from saved summary")
            result = {"status": "REPLAY_MATCH", "total_attempts": len(rows),
                      "run_dir": str(args.run_dir)}
        elif args.action == "rag":
            result = run_rag(index_dir=args.index_dir, catalog=args.catalog,
                workload=args.workload, queries_file=args.queries_file,
                output_root=args.output_root, version=args.version,
                trials_per_case=args.trials_per_case)
        else:
            config = BenchmarkConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
            result = preflight(config) if args.action == "preflight" else run(
                config, args.output_root, args.version)
    except (OSError, ValueError, KeyError, TypeError, ValidationError,
            subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
