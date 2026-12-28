"""Independent stage comparison probes; self-authored rows are not quality evidence."""

import hashlib
import importlib.util
import json
from pathlib import Path

from recipe_distillation import t23_regression, t23_stage_run
from recipe_distillation.t23_export import EXPORT_VERSION


def _t17_fixture():
    path = Path(__file__).resolve().parents[1] / "test_t17_regression.py"
    spec = importlib.util.spec_from_file_location("qa_t17_regression_fixture", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.fixture


def _t23_stage_pair(tmp_path, monkeypatch):
    export_dir, directories = _t17_fixture()(tmp_path, monkeypatch)
    export_path = export_dir / "manifest.json"
    export = json.loads(export_path.read_text())
    export["export_version"] = EXPORT_VERSION
    export_path.write_text(json.dumps(export))
    runner_sha = hashlib.sha256(Path(t23_stage_run.__file__).read_bytes()).hexdigest()
    for directory in directories.values():
        path = directory / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["t23_execution"] = manifest.pop("t17_execution")
        manifest["t23_execution"]["runner_sha256"] = runner_sha
        manifest["t23_execution"]["model"] = "Qwen/Qwen3.5-0.8B"
        path.write_text(json.dumps(manifest))
    return export_dir, directories


def test_t23_stage_pair_reports_blocked_without_human_reviews(tmp_path, monkeypatch):
    export_dir, directories = _t23_stage_pair(tmp_path, monkeypatch)
    report = t23_regression.compare_stages(
        stage_pair="adapter_to_merged", left_dir=directories["adapter"],
        right_dir=directories["merged"], left_reviews=None, right_reviews=None,
        gold_dir=tmp_path / "gold", export_dir=export_dir)
    assert report["regression_version"] == t23_regression.REGRESSION_VERSION
    assert report["status"] == "BLOCKED"
    assert report["case_count"] == 1
    assert report["issues"] == ["source_audit_missing:adapter",
                                "source_audit_missing:merged"]
