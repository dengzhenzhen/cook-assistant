"""Independent T23 export wiring probes using self-authored evidence only."""

import hashlib
import json

import pytest

from recipe_distillation import t23_export
from recipe_distillation.t23_training import REPO, REVISION


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _self_authored_paths(tmp_path, monkeypatch, *, complete_validation=True):
    gold_hash = "self-authored-gold-hash"
    route = "direct"
    binding = {"dataset_role": "final", "dataset_sha256": gold_hash,
               "base_model_revision": REVISION,
               "adapter_sha256": {"direct": "direct-adapter", "layered": "layered-adapter"}}
    report = {"stage": "final", "status": "REVIEW_REQUIRED", "blockers": [],
              "dataset_sha256": gold_hash, "case_count": 300,
              "paired_arm_rows": 2400, "comparable_arm_rows": 2400,
              "model_matrices": {"comparison_0_8b": {"runs": {
                  "finetuned": {"binding": binding},
                  "finetuned_rag": {"binding": binding}}}}}
    monkeypatch.setattr(t23_export, "_gold_snapshot",
                        lambda _path: ([{}] * 300, None, {"version": "simulated"}, gold_hash))
    monkeypatch.setattr(t23_export, "compare_four_arm_matrices",
                        lambda *_args, **_kwargs: report)
    monkeypatch.setattr(t23_export, "verify_real_pilot_artifacts",
                        lambda *_args, **_kwargs: {"adapter_model_sha256": "direct-adapter"})
    monkeypatch.setattr(t23_export, "verify_qwen35_text_files",
                        lambda *_args: {"repo": REPO, "revision": REVISION,
                                        "profile_sha256": "simulated-profile"})
    monkeypatch.setattr(t23_export, "_revision", lambda _path: "pinned-llama")
    paths = {name: tmp_path / name for name in (
        "model_dir", "profile_path", "adapter_dir", "pilot_manifest", "gold_dir",
        "strict_spec", "comparison_spec", "matrix_report", "index_dir",
        "approval_path", "selection_path", "environment", "llama_cpp", "quantizer",
        "validation_spec", "validation_report", "validation_freeze", "final_assessment")}
    paths["pilot_paths"] = {model: {r: tmp_path / model / r / "pilot-run-manifest.json"
                                   for r in ("direct", "layered")}
                            for model in ("strict_0_6b", "comparison_0_8b")}
    paths["pilot_manifest"] = paths["pilot_paths"]["comparison_0_8b"][route]
    paths["adapter_dir"] = paths["pilot_manifest"].parent / "adapter"
    _write(paths["strict_spec"], {"stage": "final", "gold_dir": str(paths["gold_dir"])})
    _write(paths["comparison_spec"], {"stage": "final", "gold_dir": str(paths["gold_dir"])})
    _write(paths["matrix_report"], report)
    if complete_validation:
        validation = {"stage": "validation", "status": "REVIEW_REQUIRED", "blockers": []}
        freeze = {"candidate": "finetuned", "reason": "self-authored"}
        assessment = {"status": "HUMAN_DECISION_REQUIRED", "blockers": [],
                      "candidate": "finetuned", "final_dataset_sha256": gold_hash,
                      "final_report_sha256": hashlib.sha256(t23_export._json(
                          report["model_matrices"]["comparison_0_8b"])).hexdigest(),
                      "quality_gates": {"direct": {"self_authored": {"passed": True}}}}
        _write(paths["validation_spec"], {"self_authored": True})
        _write(paths["validation_report"], validation)
        _write(paths["validation_freeze"], freeze)
        _write(paths["final_assessment"], assessment)
        monkeypatch.setattr(t23_export, "compare", lambda *_args: validation)
        monkeypatch.setattr(t23_export, "freeze_validation",
                            lambda *_args: freeze)
        monkeypatch.setattr(t23_export, "assess_final",
                            lambda *_args: assessment)
    _write(paths["pilot_manifest"], {"self_authored": True})
    _write(paths["approval_path"], {"self_authored": True})
    _write(paths["environment"], {"llama_cpp": {"revision": "pinned-llama"}})
    for name in ("config.json", "tokenizer_config.json", "tokenizer.json",
                 "chat_template.jinja", "model.safetensors-00001-of-00001.safetensors",
                 "model.safetensors.index.json", "LICENSE"):
        (paths["model_dir"] / name).parent.mkdir(parents=True, exist_ok=True)
        (paths["model_dir"] / name).write_bytes(b"self-authored model fixture")
    for name in ("adapter_model.safetensors", "adapter_config.json"):
        (paths["adapter_dir"] / name).parent.mkdir(parents=True, exist_ok=True)
        (paths["adapter_dir"] / name).write_bytes(b"self-authored adapter fixture")
    for file in (paths["llama_cpp"] / "convert_hf_to_gguf.py", paths["quantizer"],
                 paths["quantizer"].parent / "llama-server"):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"self-authored tool fixture")
    _write(paths["selection_path"], {"selection_version": "t23-export-selection-1",
        "status": "approved_for_export", "model": REPO, "candidate": "finetuned",
        "route": route, "final_matrix_sha256": _sha(paths["matrix_report"]),
        "reviewer_id": "simulated-reviewer", "approved_at": "2026-12-01T00:00:00Z",
        "selected_binding": binding, "pilot_manifest_sha256": _sha(paths["pilot_manifest"]),
        "validation_freeze_sha256": _sha(paths["validation_freeze"])
            if complete_validation else None,
        "final_assessment_sha256": _sha(paths["final_assessment"])
            if complete_validation else None})
    return paths, report


def test_self_authored_selected_route_is_bound_to_adapter_and_matrix(tmp_path, monkeypatch):
    paths, _ = _self_authored_paths(tmp_path, monkeypatch)
    result = t23_export.preflight(**paths)
    assert result["status"] == "PREFLIGHT_ONLY_NO_EXPORT"
    assert result["route"] == "direct"
    assert result["candidate"] == "finetuned"
    assert result["adapter"]["pilot_manifest_sha256"] == _sha(paths["pilot_manifest"])
    paths["adapter_dir"] = paths["pilot_paths"]["comparison_0_8b"]["layered"].parent / "adapter"
    with pytest.raises(ValueError, match="selected adapter"):
        t23_export.preflight(**paths)


def test_changed_matrix_or_selected_binding_is_rejected(tmp_path, monkeypatch):
    paths, report = _self_authored_paths(tmp_path, monkeypatch)
    changed = dict(report, case_count=299)
    _write(paths["matrix_report"], changed)
    with pytest.raises(ValueError, match="full matrix"):
        t23_export.preflight(**paths)
    _write(paths["matrix_report"], report)
    selection = json.loads(paths["selection_path"].read_text())
    selection["final_matrix_sha256"] = _sha(paths["matrix_report"])
    selection["selected_binding"] = {**selection["selected_binding"],
                                     "adapter_sha256": {"direct": "wrong-adapter"}}
    _write(paths["selection_path"], selection)
    with pytest.raises(ValueError, match="selected adapter"):
        t23_export.preflight(**paths)


def test_self_authored_merge_snapshots_selected_adapter_and_cannot_overwrite(tmp_path,
                                                                              monkeypatch):
    paths, _ = _self_authored_paths(tmp_path, monkeypatch)

    def simulated_merger(model_dir, adapter_dir, merged_dir):
        assert model_dir == paths["model_dir"]
        assert adapter_dir == paths["adapter_dir"]
        for name in ("config.json", "tokenizer_config.json", "tokenizer.json",
                     "chat_template.jinja"):
            (merged_dir / name).write_bytes((model_dir / name).read_bytes())
        (merged_dir / "model.safetensors").write_bytes(b"self-authored merged fixture")

    output_root = tmp_path / "output"
    result = t23_export.merge(paths=paths, output_root=output_root, version="synthetic",
                              merger=simulated_merger)
    target = output_root / "synthetic"
    assert result["status"] == "MERGED_PENDING_PREPOST_QUALITY"
    assert json.loads((target / "manifest.json").read_text()) == result
    assert _sha(target / "adapter_snapshot/adapter_model.safetensors") == _sha(
        paths["adapter_dir"] / "adapter_model.safetensors")
    with pytest.raises(FileExistsError, match="already exists"):
        t23_export.merge(paths=paths, output_root=output_root, version="synthetic",
                         merger=simulated_merger)


def test_export_requires_validation_freeze_and_quality_assessment(tmp_path, monkeypatch):
    paths, _ = _self_authored_paths(tmp_path, monkeypatch, complete_validation=False)
    # A selected four-arm matrix alone contains no T16 assessment or validation freeze.
    # The current T23 export API has no paths for either artifact.
    with pytest.raises(ValueError, match="validation freeze and final quality assessment"):
        t23_export.preflight(**paths)


def test_rehashed_failed_quality_gate_still_blocks_before_model_pin(tmp_path, monkeypatch):
    paths, _ = _self_authored_paths(tmp_path, monkeypatch)
    failed = json.loads(paths["final_assessment"].read_text())
    failed["quality_gates"]["direct"]["self_authored"]["passed"] = False
    _write(paths["final_assessment"], failed)
    monkeypatch.setattr(t23_export, "assess_final", lambda *_args: failed)
    selection = json.loads(paths["selection_path"].read_text())
    selection["final_assessment_sha256"] = _sha(paths["final_assessment"])
    _write(paths["selection_path"], selection)

    def forbidden(*_args):
        pytest.fail("base model inspected despite failed final quality gate")

    monkeypatch.setattr(t23_export, "verify_qwen35_text_files", forbidden)
    with pytest.raises(ValueError, match="validation freeze or final quality assessment"):
        t23_export.preflight(**paths)


def test_selection_cannot_change_frozen_candidate(tmp_path, monkeypatch):
    paths, _ = _self_authored_paths(tmp_path, monkeypatch)
    selection = json.loads(paths["selection_path"].read_text())
    selection["candidate"] = "finetuned_rag"
    _write(paths["selection_path"], selection)
    with pytest.raises(ValueError, match="explicit 0.8B export selection"):
        t23_export.preflight(**paths)
