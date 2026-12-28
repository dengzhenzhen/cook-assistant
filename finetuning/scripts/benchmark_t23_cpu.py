"""Run a reviewed Qwen3.5 export on T18's CPU measurement engine."""

import argparse
import json
from pathlib import Path

from recipe_distillation.t18_benchmark import BenchmarkConfig
from recipe_distillation.t23_cpu import preflight, run, verify_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "run", "verify"))
    parser.add_argument("--config", type=Path)
    for name in ("export_dir", "budget", "selection"):
        parser.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--version")
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    try:
        kwargs = {"export_dir": args.export_dir, "budget_path": args.budget,
                  "selection_path": args.selection}
        if args.action == "verify":
            if args.run_dir is None:
                raise ValueError("T23 verify needs --run-dir")
            result = verify_report(args.run_dir, **kwargs)
        elif args.config is None:
            raise ValueError("T23 preflight/run needs --config")
        else:
            config = BenchmarkConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
            if args.action == "run":
                if args.output_root is None or not args.version:
                    raise ValueError("T23 run needs an immutable output root and version")
                result = run(config, **kwargs, output_root=args.output_root, version=args.version)
            else:
                result = preflight(config, **kwargs)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
