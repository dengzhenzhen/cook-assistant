"""T23 export fails before loading a model when real Gold is absent."""

import json
import runpy
from pathlib import Path

import pytest

from recipe_distillation.t23_export import convert_f16, merge, preflight, quantize


def _missing_gold(tmp_path):
    names = ("model_dir", "profile_path", "adapter_dir", "pilot_manifest", "gold_dir",
             "strict_spec", "comparison_spec", "matrix_report", "index_dir",
             "approval_path", "selection_path", "environment", "llama_cpp", "quantizer",
             "validation_spec", "validation_report", "validation_freeze", "final_assessment")
    return {**{name: tmp_path / name for name in names},
            "pilot_paths": {model: {route: tmp_path / f"{model}-{route}"
                                    for route in ("direct", "layered")}
                            for model in ("strict_0_6b", "comparison_0_8b")}}


def test_t23_export_rejects_missing_gold_before_merger_or_output(tmp_path):
    paths = _missing_gold(tmp_path)

    def forbidden(*_args):
        pytest.fail("T23 model or adapter loaded before frozen Gold gate")

    with pytest.raises((OSError, ValueError)):
        merge(paths=paths, output_root=tmp_path / "output", version="fixture", merger=forbidden)
    assert not (tmp_path / "output").exists()


def test_t23_export_rejects_nonfrozen_gold_before_matrix_claims(tmp_path, monkeypatch):
    paths = _missing_gold(tmp_path)
    monkeypatch.setattr("recipe_distillation.t23_export._gold_snapshot",
                        lambda _path: ([], [], {"version": "self-authored"}, "hash"))
    with pytest.raises(ValueError, match="at least 300 frozen Gold"):
        preflight(**paths)


def test_t23_export_requires_validation_and_assessment_before_model_load(tmp_path,
                                                                          monkeypatch):
    paths = _missing_gold(tmp_path)
    gold_hash = "self-authored-gold"
    report = {"stage": "final", "status": "REVIEW_REQUIRED", "blockers": [],
              "dataset_sha256": gold_hash, "case_count": 300,
              "paired_arm_rows": 2400, "comparable_arm_rows": 2400,
              "model_matrices": {"comparison_0_8b": {}}}
    monkeypatch.setattr("recipe_distillation.t23_export._gold_snapshot",
                        lambda _path: ([{}] * 300, None, {"version": "SIMULATED"},
                                       gold_hash))
    monkeypatch.setattr("recipe_distillation.t23_export.compare_four_arm_matrices",
                        lambda *_args, **_kwargs: report)
    monkeypatch.setattr("recipe_distillation.t23_export.verify_qwen35_text_files",
                        lambda *_args: pytest.fail("model inspected before validation gate"))
    for name in ("strict_spec", "comparison_spec"):
        paths[name].write_text(json.dumps({"stage": "final",
                                          "gold_dir": str(paths["gold_dir"])}))
    paths["matrix_report"].write_text(json.dumps(report))
    with pytest.raises(ValueError, match="validation freeze and final quality assessment"):
        preflight(**paths)


def test_t23_export_cli_requires_four_pilot_paths(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/export_t23_quantized.py"
    load_paths = runpy.run_path(str(script))["_paths"]

    config = tmp_path / "config.json"
    paths = _missing_gold(tmp_path)
    data = {key: str(value) for key, value in paths.items() if key != "pilot_paths"}
    data["pilot_paths"] = {"comparison_0_8b": {"direct": "self-authored"}}
    config.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="four route-specific"):
        load_paths(config)


def test_qwen35_gguf_prompt_uses_its_default_template_and_token_ids():
    from recipe_distillation.t17_stage_run import _render_gguf_prompt

    class BatchEncodingToy:
        def apply_chat_template(self, _chat, **kwargs):
            assert kwargs == {"add_generation_prompt": True, "tokenize": kwargs["tokenize"]}
            return {"input_ids": [10, 11, 12], "attention_mask": [1, 1, 1]} if kwargs[
                "tokenize"] else "<start>鸡蛋<assistant>"

    prompt, ids = _render_gguf_prompt(BatchEncodingToy(), [{"role": "user",
                                                            "content": "鸡蛋"}],
                                      model="Qwen/Qwen3.5-0.8B")
    assert prompt == "<start>鸡蛋<assistant>"
    assert ids == [10, 11, 12]


def test_t23_stage_transitions_require_real_review_before_commands(tmp_path):
    export = tmp_path / "export"
    export.mkdir()
    (export / "manifest.json").write_text(json.dumps({
        "export_version": "t23-text-export-1", "status": "MERGED_PENDING_PREPOST_QUALITY"}))

    def forbidden(*_args, **_kwargs):
        pytest.fail("converter launched before stage quality proof")

    with pytest.raises((ValueError, OSError, KeyError)):
        convert_f16(export, python=tmp_path / "python", llama_cpp=tmp_path / "llama",
                    quality_report=tmp_path / "report", approval=tmp_path / "approval",
                    command=forbidden)
    (export / "manifest.json").write_text(json.dumps({
        "export_version": "t23-text-export-1", "status": "F16_PENDING_QUALITY"}))
    with pytest.raises((ValueError, OSError, KeyError)):
        quantize(export, quantizer=tmp_path / "quantizer",
                 quality_report=tmp_path / "report", approval=tmp_path / "approval",
                 command=forbidden)
