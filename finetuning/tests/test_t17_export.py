"""Self-authored T17 format and command tests; no real export or Gold quality run."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from safetensors.numpy import save_file

import recipe_distillation.t17_export as export
from recipe_distillation.ablation import VERSION as ABLATION_VERSION
from recipe_distillation.pilot_runner import _sha_report


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False))
    return path


def synthetic_paths(tmp_path, monkeypatch):
    model = tmp_path / "model"
    model.mkdir()
    write(model / "config.json", {"eos_token_id": 1, "bos_token_id": 2})
    (model / "model.safetensors").write_bytes(b"self-authored weight bytes")
    write(model / "tokenizer_config.json", {"chat_template": "self-authored template"})
    write(model / "tokenizer.json", {"toy": True})
    pin = {"student": {"repo": "Qwen/Qwen3-0.6B", "revision": "pinned-revision",
                       "mode": "text-only, non-thinking",
                       "config_sha256": sha(model / "config.json"),
                       "model_safetensors_sha256": sha(model / "model.safetensors"),
                       "tokenizer_config_sha256": sha(model / "tokenizer_config.json"),
                       "chat_template_sha256": hashlib.sha256(
                           b"self-authored template").hexdigest(),
                       "chat_template_kwargs": {"enable_thinking": False}},
           "llama_cpp": {"revision": "pinned-llama"}}
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    save_file({"lora_A.weight": np.ones((2, 2), dtype=np.float32),
               "lora_B.weight": np.ones((2, 2), dtype=np.float32)},
              str(adapter / "adapter_model.safetensors"))
    write(adapter / "adapter_config.json", {"peft_type": "LORA", "task_type": "CAUSAL_LM",
                                            "base_model_name_or_path": "old-local-path",
                                            "r": 16})
    curve_path = write(tmp_path / "training-curve.json", {"format": "t15-training-curve-1",
        "history": [{"step": 1, "loss": 0.8}, {"step": 2, "eval_loss": 0.7}]})
    pilot = {"real_model_training": True, "execution_scope": "FULL_PILOT",
             "test_or_gold_used_for_tuning": False, "train_rows": 2000,
             "validation_rows": 1, "route": "direct",
             "preflight": {"model": {"revision": "pinned-revision"},
                           "config": {"rank": 16}, "tokenizer": {"toy": True}},
             "trainer": {"adapter_model_sha256": sha(adapter / "adapter_model.safetensors"),
                         "adapter_config_sha256": sha(adapter / "adapter_config.json"),
                         "training_curve_sha256": sha(curve_path),
                         "reload_generated_tokens": [1],
                         "reload_binding": {"adapter_model_sha256": sha(
                             adapter / "adapter_model.safetensors"),
                             "model_revision": "pinned-revision",
                             "tokenizer_sha256": hashlib.sha256(json.dumps({"toy": True},
                                 sort_keys=True).encode()).hexdigest(),
                             "prompt_token_ids_sha256": "a" * 64}}}
    pilot["preflight_sha256"] = _sha_report(pilot["preflight"])
    pilot_path = write(tmp_path / "pilot.json", pilot)
    matrix = {"version": ABLATION_VERSION, "stage": "final", "status": "REVIEW_REQUIRED",
              "blockers": [], "dataset_sha256": "gold-hash",
              "case_count": 300, "runs": {"finetuned": {"binding": {
                  "adapter_sha256": {"direct": sha(adapter / "adapter_model.safetensors")},
                  "base_model_revision": "pinned-revision", "dataset_sha256": "gold-hash",
                  "dataset_role": "final", "model_input_policy": "request_only_base"}}}}
    for group in ("base", "base_rag", "finetuned_rag"):
        matrix["runs"][group] = {"binding": {"base_model_revision": "pinned-revision",
            "dataset_sha256": "gold-hash", "dataset_role": "final"}}
    matrix_path = write(tmp_path / "matrix.json", matrix)
    assessment = {"version": ABLATION_VERSION, "status": "HUMAN_DECISION_REQUIRED",
                  "blockers": [], "candidate": "finetuned", "final_dataset_sha256": "gold-hash",
                  "final_report_sha256": export._sha(export._json(matrix)),
                  "validation_report_sha256": "validation-report",
                  "quality_gates": {"direct": {"toy": {"passed": True}}}}
    assessment_path = write(tmp_path / "assessment.json", assessment)
    freeze = {"version": ABLATION_VERSION, "candidate": "finetuned",
              "validation_report_sha256": "validation-report"}
    freeze["freeze_sha256"] = export._sha(export._json(freeze))
    freeze_path = write(tmp_path / "freeze.json", freeze)
    license_file = tmp_path / "LICENSE"
    license_file.write_text("self-authored Apache-2.0 format fixture")
    decision = {"selection_version": "t17-selection-1", "status": "approved_for_export",
                "candidate": "finetuned", "route": "direct", "reviewer_id": "fixture-reviewer",
                "approved_at": "2026-11-29T00:00:00Z",
                "final_matrix_sha256": sha(matrix_path),
                "final_assessment_sha256": sha(assessment_path),
                "validation_freeze_sha256": sha(freeze_path),
                "gold_manifest_sha256": "gold-hash", "license_id": "Apache-2.0",
                "license_sha256": sha(license_file)}
    llama = tmp_path / "llama"
    llama.mkdir()
    (llama / "convert_hf_to_gguf.py").write_text("# self-authored converter fixture")
    quantizer = llama / "llama-quantize"
    quantizer.write_text("#!/bin/sh\nexit 0\n")
    quantizer.chmod(0o755)
    server = llama / "llama-server"
    server.write_text("#!/bin/sh\nexit 0\n")
    server.chmod(0o755)
    monkeypatch.setattr(export, "_gold_snapshot", lambda _: (
        [{}] * 300, [], {"version": "self-authored-gold"}, "gold-hash"))
    monkeypatch.setattr(export, "_revision", lambda _: "pinned-llama")
    monkeypatch.setattr(export, "compare", lambda _: matrix)
    monkeypatch.setattr(export, "assess_final", lambda *_: assessment)
    spec = write(tmp_path / "spec.json", {"stage": "final", "gold_dir": str(tmp_path / "gold")})
    return {"environment": write(tmp_path / "environment.json", pin), "model_dir": model,
            "adapter_dir": adapter, "pilot_manifest": pilot_path,
            "final_matrix": matrix_path, "final_assessment": assessment_path,
            "validation_freeze": freeze_path, "final_spec": spec,
            "selection": write(tmp_path / "decision.json", decision),
            "gold_dir": tmp_path / "gold", "llama_cpp": llama,
            "quantizer": quantizer, "license_file": license_file}


def test_preflight_requires_real_pilot_and_t16_gate_before_loading_model(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)
    report = export.preflight(**paths)
    assert report["status"] == "PREFLIGHT_ONLY_NO_EXPORT"
    assert report["adapter"]["saved_base_path"] == "old-local-path"
    pilot = json.loads(paths["pilot_manifest"].read_text())
    pilot["real_model_training"] = False
    write(paths["pilot_manifest"], pilot)
    with pytest.raises(ValueError, match="real T15"):
        export.preflight(**paths)
    pilot["real_model_training"] = True
    write(paths["pilot_manifest"], pilot)
    assessment = json.loads(paths["final_assessment"].read_text())
    assessment["status"] = "BLOCKED"
    write(paths["final_assessment"], assessment)
    with pytest.raises(ValueError, match="verified T16 four-arm Gold snapshots"):
        export.preflight(**paths)


def test_preflight_rejects_single_arm_even_if_self_report_is_signed(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)
    matrix = json.loads(paths["final_matrix"].read_text())
    matrix["runs"] = {"finetuned": matrix["runs"]["finetuned"]}
    write(paths["final_matrix"], matrix)
    with pytest.raises(ValueError, match="four-arm Gold snapshots"):
        export.preflight(**paths)


def test_toy_merge_is_versioned_and_records_file_hashes(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)
    def toy_merger(model_dir, _adapter_dir, merged_dir):
        for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
            (merged_dir / name).write_bytes((model_dir / name).read_bytes())
        (merged_dir / "model.safetensors").write_bytes(b"toy merged bytes")

    result = export.merge(paths=paths, output_root=tmp_path / "out", version="v1",
                          merger=toy_merger)
    assert result["status"] == "MERGED_PENDING_PREPOST_QUALITY"
    assert result["merged_weight_sha256"] == sha(tmp_path / "out/v1/merged_hf/model.safetensors")
    with pytest.raises(FileExistsError):
        export.merge(paths=paths, output_root=tmp_path / "out", version="v1",
                     merger=toy_merger)


def test_conversion_requires_reviewed_stage_and_uses_pinned_argv(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)
    def toy_merger(model_dir, _adapter_dir, merged_dir):
        for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
            (merged_dir / name).write_bytes((model_dir / name).read_bytes())
        (merged_dir / "model.safetensors").write_bytes(b"toy merged bytes")

    export.merge(paths=paths, output_root=tmp_path / "out", version="v1", merger=toy_merger)
    directory = tmp_path / "out/v1"
    with pytest.raises(FileNotFoundError):
        export.convert_f16(directory, python=Path("python"), llama_cpp=paths["llama_cpp"],
                           quality_report=tmp_path / "missing", approval=tmp_path / "missing")
    monkeypatch.setattr(export, "_approval", lambda *_: {"self_authored_fixture": True})
    calls = []
    def toy_command(argv, *, log, timeout):
        calls.append((argv, log.name, timeout))
        Path(argv[argv.index("--outfile") + 1]).write_bytes(b"toy F16 GGUF")

    result = export.convert_f16(directory, python=Path("python"), llama_cpp=paths["llama_cpp"],
        quality_report=tmp_path / "unused", approval=tmp_path / "unused", command=toy_command)
    assert result["status"] == "F16_PENDING_QUALITY"
    assert calls[0][0][-2] == "--outtype" and calls[0][0][-1] == "f16"
    def toy_quantize(argv, *, log, timeout):
        calls.append((argv, log.name, timeout))
        Path(argv[2]).write_bytes(argv[3].encode())

    result = export.quantize(directory, quantizer=paths["quantizer"],
        quality_report=tmp_path / "unused", approval=tmp_path / "unused", command=toy_quantize)
    assert result["status"] == "QUANTIZED_PENDING_REGRESSION"
    assert {call[0][-1] for call in calls[1:]} == set(export.QUANT_TYPES.values())
    assert all(item["calibration"] is None for item in result["quantized"].values())


def test_conversion_refuses_changed_merged_weight_before_invoking_converter(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)

    def toy_merge(model_dir, _adapter_dir, output):
        for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
            (output / name).write_bytes((model_dir / name).read_bytes())
        (output / "model.safetensors").write_bytes(b"self-authored merged weights")

    export.merge(paths=paths, output_root=tmp_path / "out", version="v1", merger=toy_merge)
    directory = tmp_path / "out/v1"
    monkeypatch.setattr(export, "_approval", lambda *_: {"self_authored_fixture": True})
    (directory / "merged_hf/model.safetensors").write_bytes(b"changed after review")
    calls = []
    with pytest.raises(ValueError, match="approved merged artifact changed"):
        export.convert_f16(directory, python=Path("python"), llama_cpp=paths["llama_cpp"],
            quality_report=tmp_path / "unused", approval=tmp_path / "unused",
            command=lambda *_args, **_kwargs: calls.append(1))
    assert calls == []
    assert not (directory / "f16.gguf").exists()


def test_failed_quantization_cleans_partial_outputs_and_keeps_stage_pending(tmp_path, monkeypatch):
    directory = tmp_path / "export"
    directory.mkdir()
    f16 = directory / "f16.gguf"
    f16.write_bytes(b"self-authored f16")
    quantizer = tmp_path / "llama-quantize"
    quantizer.write_bytes(b"self-authored quantizer")
    write(directory / "manifest.json", {
        "export_version": export.EXPORT_VERSION, "status": "F16_PENDING_QUALITY",
        "converter": {"quantizer_sha256": sha(quantizer)}, "f16": {"sha256": sha(f16)}})
    monkeypatch.setattr(export, "_approval", lambda *_: {"self_authored_fixture": True})
    calls = []

    def fail_on_second(argv, *, log, timeout):
        calls.append(argv)
        Path(argv[2]).write_bytes(b"partial")
        if len(calls) == 2:
            raise RuntimeError("self-authored quantizer failure")

    with pytest.raises(RuntimeError, match="quantizer failure"):
        export.quantize(directory, quantizer=quantizer, quality_report=tmp_path / "unused",
                        approval=tmp_path / "unused", command=fail_on_second)
    assert not list(directory.glob("q*.gguf"))
    assert json.loads((directory / "manifest.json").read_text())["status"] == "F16_PENDING_QUALITY"


def test_stage_approval_cannot_use_short_self_report(tmp_path):
    report = write(tmp_path / "report.json", {"status": "REVIEW_REQUIRED",
        "stage_pair": "adapter_to_merged", "issues": []})
    approval = write(tmp_path / "approval.json", {
        "approval_version": "t17-stage-approval-1", "stage": "adapter_to_merged",
        "status": "approved_after_review", "report_sha256": sha(report),
        "reviewer_id": "fixture", "approved_at": "2026-11-29T00:00:00Z"})
    current = {"gold_manifest_sha256": "gold-hash",
               "adapter": {"files": {"adapter_model.safetensors": {"sha256": "adapter"}}},
               "merged_weight_sha256": "merged"}
    with pytest.raises(ValueError, match="stage quality approval"):
        export._approval(approval, report, "adapter_to_merged", current)
