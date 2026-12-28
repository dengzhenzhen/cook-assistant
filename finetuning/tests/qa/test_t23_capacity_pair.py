"""Independent T23 paired CPU/cost boundaries using self-authored evidence."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from recipe_distillation import t23_capacity
from recipe_distillation.pilot_evidence import verify_real_pilot_artifacts
from recipe_distillation.pilot_runner import _sha_report
from recipe_distillation.t23_matrix import _verified_trials


def _fixture(filename: str, name: str):
    path = Path(__file__).resolve().parents[1] / filename
    spec = importlib.util.spec_from_file_location(f"qa_{path.stem}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, name)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _declared_pair(tmp_path, monkeypatch):
    paths = _fixture("test_t23_capacity.py", "_fixture")(tmp_path, monkeypatch)
    approval_path, pilot_paths, loaded = _fixture(
        "qa/test_t23_paired_trials.py", "_four_declared_pilots")(tmp_path)
    paths["strict_pilot"] = pilot_paths["strict_0_6b"]["direct"]
    paths["comparison_pilot"] = pilot_paths["comparison_0_8b"]["direct"]
    monkeypatch.setattr(t23_capacity, "verify_real_pilot_artifacts",
                        verify_real_pilot_artifacts)
    for export_key, pilot_key in (("strict_export", "strict_pilot"),
                                  ("comparison_export", "comparison_pilot")):
        export_path = paths[export_key] / "manifest.json"
        manifest = json.loads(export_path.read_text())
        pilot = paths[pilot_key]
        manifest["adapter"]["pilot_manifest_sha256"] = _sha(pilot)
        manifest["adapter"]["files"]["adapter_model.safetensors"]["sha256"] = (
            json.loads(pilot.read_text())["trainer"]["adapter_model_sha256"])
        if export_key == "comparison_export":
            manifest["matrix"] = {"approval_sha256": _sha(approval_path)}
        export_path.write_text(json.dumps(manifest))
    evidence_path = paths["comparison_evidence"]
    evidence = json.loads(evidence_path.read_text())
    evidence["approval_path"] = str(approval_path)
    evidence["pilot_paths"] = {model: {route: str(path) for route, path in routes.items()}
                               for model, routes in pilot_paths.items()}
    evidence_path.write_text(json.dumps(evidence))
    matrix = {"stage": "final", "status": "REVIEW_REQUIRED", "blockers": [],
              "dataset_sha256": "gold",
              "trial_evidence": _verified_trials(approval_path, pilot_paths, loaded)}
    matrix_path = Path(evidence["matrix_report"])
    matrix_path.write_text(json.dumps(matrix))
    comparison_export_path = paths["comparison_export"] / "manifest.json"
    comparison_export = json.loads(comparison_export_path.read_text())
    comparison_export["matrix"].update({"report_sha256": _sha(matrix_path),
        "strict_spec_sha256": _sha(Path(evidence["strict_spec"])),
        "comparison_spec_sha256": _sha(Path(evidence["comparison_spec"])),
        "approval_sha256": _sha(approval_path)})
    comparison_export_path.write_text(json.dumps(comparison_export))
    monkeypatch.setattr(t23_capacity, "compare_four_arm_matrices",
                        lambda *_args, **_kwargs: {**matrix,
                            "trial_evidence": _verified_trials(approval_path,
                                                                 pilot_paths, loaded)})
    return paths


def test_complete_self_authored_pilots_keep_training_cash_unknown(tmp_path, monkeypatch):
    paths = _declared_pair(tmp_path, monkeypatch)
    report = t23_capacity.compare(**paths)
    assert report["winner"] is None
    assert report["cost"]["deployment_cash_usd"] is None
    assert report["cost"]["cash_per_automatic_success_usd"] is None


def test_pair_rejects_pilots_from_different_frozen_comparison_approvals(tmp_path,
                                                                         monkeypatch):
    paths = _declared_pair(tmp_path, monkeypatch)
    pilot_path = paths["comparison_pilot"]
    pilot = json.loads(pilot_path.read_text())
    original = pilot["preflight"]["comparison_budget_identity"]
    pilot["preflight"]["comparison_budget_identity"] = "other-frozen-approval"
    pilot["preflight_sha256"] = _sha_report(pilot["preflight"])
    pilot_path.write_text(json.dumps(pilot))
    ledger_path = pilot_path.parent / "pilot-budget-state.json"
    ledger = json.loads(ledger_path.read_text())
    ledger["preflight_sha256"] = pilot["preflight_sha256"]
    ledger_path.write_text(json.dumps(ledger))
    assert original != pilot["preflight"]["comparison_budget_identity"]
    assert verify_real_pilot_artifacts(pilot_path, route="direct",
                                       model="Qwen/Qwen3.5-0.8B")
    export_path = paths["comparison_export"] / "manifest.json"
    export = json.loads(export_path.read_text())
    export["adapter"]["pilot_manifest_sha256"] = _sha(pilot_path)
    export_path.write_text(json.dumps(export))
    with pytest.raises(ValueError, match="frozen comparison approval"):
        t23_capacity.compare(**paths)


def test_pair_rejects_different_llama_server_binary_sha(tmp_path, monkeypatch):
    paths = _declared_pair(tmp_path, monkeypatch)
    report_path = paths["comparison_run"] / "manifest.json"
    report = json.loads(report_path.read_text())
    report["config"]["server_sha256"] = "d" * 64
    report["server_sha256"] = "d" * 64
    report_path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="server|backend|binary"):
        t23_capacity.compare(**paths)


def test_pair_rejects_different_llama_cpp_revision(tmp_path, monkeypatch):
    paths = _declared_pair(tmp_path, monkeypatch)
    report_path = paths["comparison_run"] / "manifest.json"
    report = json.loads(report_path.read_text())
    report["config"]["llama_cpp_revision"] = "c" * 40
    report_path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="server binary|settings"):
        t23_capacity.compare(**paths)


def test_pair_rechecks_unselected_route_in_four_pilot_approval(tmp_path, monkeypatch):
    paths = _declared_pair(tmp_path, monkeypatch)
    evidence = json.loads(paths["comparison_evidence"].read_text())
    layered = Path(evidence["pilot_paths"]["comparison_0_8b"]["layered"])
    (layered.parent / "training-curve.json").write_text('{"history": []}')
    with pytest.raises(ValueError, match="adapter or training curve"):
        t23_capacity.compare(**paths)


@pytest.mark.parametrize("model,route", [
    ("Qwen/Qwen3-0.6B", "direct"),
    ("Qwen/Qwen3.5-0.8B", "direct"),
])
def test_pair_rechecks_selected_route_receipt(tmp_path, monkeypatch, model, route):
    paths = _declared_pair(tmp_path, monkeypatch)
    evidence = json.loads(paths["comparison_evidence"].read_text())
    approval_path = Path(evidence["approval_path"])
    for receipt_path in (approval_path.parent / ".t23-trials").glob("*.json"):
        receipt = json.loads(receipt_path.read_text())
        if receipt["model"] == model and receipt["route"] == route:
            receipt["target"] = "other-output"
            receipt_path.write_text(json.dumps(receipt))
            break
    else:
        pytest.fail("selected direct receipt fixture missing")
    with pytest.raises(ValueError, match="reserved model/route trial"):
        t23_capacity.compare(**paths)


def test_pair_rejects_changed_four_arm_matrix_report(tmp_path, monkeypatch):
    paths = _declared_pair(tmp_path, monkeypatch)
    evidence = json.loads(paths["comparison_evidence"].read_text())
    report_path = Path(evidence["matrix_report"])
    report = json.loads(report_path.read_text())
    report["dataset_sha256"] = "changed-gold"
    report_path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="frozen four-route approval"):
        t23_capacity.compare(**paths)
