"""Qwen3.5 export-stage comparisons on T17's frozen Gold metric contract."""

from pathlib import Path

from .pilot_training import _file_sha
from .t17_regression import compare_stages as compare_t17_stages
from .t23_export import EXPORT_VERSION

REGRESSION_VERSION = "t23-regression-1"


def compare_stages(*, stage_pair: str, left_dir: Path, right_dir: Path,
                   left_reviews: Path | None, right_reviews: Path | None,
                   gold_dir: Path, export_dir: Path) -> dict:
    """Require real Qwen3.5 stage runner evidence, with unchanged T17 metric rules."""
    return compare_t17_stages(
        stage_pair=stage_pair, left_dir=left_dir, right_dir=right_dir,
        left_reviews=left_reviews, right_reviews=right_reviews,
        gold_dir=gold_dir, export_dir=export_dir, export_version=EXPORT_VERSION,
        execution_key="t23_execution",
        runner_sha256=_file_sha(Path(__file__).with_name("t23_stage_run.py")),
        regression_version=REGRESSION_VERSION)
