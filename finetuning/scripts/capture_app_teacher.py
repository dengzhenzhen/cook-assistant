"""Validate one licensed text source and raw App DeepSeek answer offline."""

import argparse
import json
import os
import tempfile
from pathlib import Path

from recipe_distillation.app_teacher import capture_app_text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("capture output already exists")
    try:
        record = json.loads(args.input.read_text(encoding="utf-8"))
        result = capture_app_text(record)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=args.output.parent, delete=False
            ) as handle:
                temporary = Path(handle.name)
                json.dump(result, handle, ensure_ascii=False, sort_keys=True, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.link(temporary, args.output)
        finally:
            if temporary is not None:
                temporary.unlink()
    except (ValueError, OSError, json.JSONDecodeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
