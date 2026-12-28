"""Self-authored v3 approval receipts; no real training or human approval."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from safetensors.numpy import save_file

from recipe_distillation.pilot_runner import _sha_report
from recipe_distillation.pilot_training import PilotConfig
from recipe_distillation.t23_matrix import _verified_trials
from recipe_distillation.t23_pilot import _comparison_budget, _reserve_full_pilot, _sha_json


def _fixture(tmp_path):
    config = PilotConfig.model_validate_json((Path(__file__).resolve().parents[1] /
                                              "configs/t15-pilot-v1.json").read_text())
    strict = {"pack_manifest_sha256": {"direct": "direct", "layered": "layered"}}
    comparison = {"case_count": 300}
    path = tmp_path / "approval.json"
    value = {"version": "t23-stage2-budget-3", "status": "frozen_before_training",
             "approved_by": "self-authored-fixture", "approved_at": "2026-12-01T00:00:00Z",
             "approval_path": str(path.resolve()),
             "strict_preflight_sha256": _sha_json(strict),
             "comparison_sha256": _sha_json(comparison),
             "qwen35_profile_sha256": "profile",
             "pack_manifest_sha256": strict["pack_manifest_sha256"],
             "routes": ["direct", "layered"], "max_trials_per_model": 2,
             "max_trials_per_route": 1,
             "max_runtime_seconds_per_route": config.max_runtime_seconds,
             "max_spend_usd_per_route": config.max_spend_usd,
             "max_total_runtime_seconds_per_model": 2 * config.max_runtime_seconds,
             "max_total_spend_usd_per_model": 2 * config.max_spend_usd}
    path.write_text(json.dumps(value), encoding="utf-8")
    return path, value, strict, comparison, config


def test_one_v3_approval_reserves_each_model_and_route_once(tmp_path):
    path, approval, strict, comparison, config = _fixture(tmp_path)
    _comparison_budget(path, strict_report=strict, comparison=comparison,
                       profile_sha="profile", config=config)
    for model in ("Qwen/Qwen3-0.6B", "Qwen/Qwen3.5-0.8B"):
        report = {"comparison_budget_identity": _sha_json(approval),
                  "comparison_budget_version": approval["version"],
                  "model": {"repo": model}}
        for route in ("direct", "layered"):
            target = tmp_path / model.split("/")[-1] / route
            with _reserve_full_pilot(path, report, target, None, route=route):
                pass
            with pytest.raises(ValueError, match="already reserved"):
                with _reserve_full_pilot(path, report, target / "second", None, route=route):
                    pytest.fail("a second full pilot reused one model and route")
            with _reserve_full_pilot(path, report, target, target / "checkpoint-1",
                                     route=route):
                pass


@pytest.mark.parametrize("field,value", [
    ("routes", ["direct"]), ("max_trials_per_model", 1),
    ("max_trials_per_route", True), ("max_total_runtime_seconds_per_model", 3600),
    ("max_total_spend_usd_per_model", float("nan")),
])
def test_v3_approval_rejects_unbalanced_or_nonfinite_caps(tmp_path, field, value):
    path, approval, strict, comparison, config = _fixture(tmp_path)
    approval[field] = value
    path.write_text(json.dumps(approval), encoding="utf-8")
    with pytest.raises(ValueError, match="not frozen"):
        _comparison_budget(path, strict_report=strict, comparison=comparison,
                           profile_sha="profile", config=config)


def test_v3_receipt_requires_frozen_model_and_route(tmp_path):
    path, approval, *_ = _fixture(tmp_path)
    report = {"comparison_budget_identity": _sha_json(approval),
              "comparison_budget_version": approval["version"],
              "model": {"repo": "Qwen/Qwen3.5-0.8B"}}
    with pytest.raises(ValueError, match="route and model"):
        with _reserve_full_pilot(path, report, tmp_path / "run", None):
            pytest.fail("unbound model trial admitted")


def _complete_trials(tmp_path):
    path, approval, _, _, config = _fixture(tmp_path)
    original = {"pack_manifest_sha256": approval["pack_manifest_sha256"],
                "gold_manifest_sha256": "gold", "prompt_sha256": "prompt",
                "response_schema_sha256": "schema", "rules_sha256": "rules",
                "config": config.model_dump(), "budget_sha256": "t15-budget",
                "model": {"repo": "Qwen/Qwen3-0.6B", "revision": "strict-rev"},
                "tokenizer": {"revision": "strict-tok"}}
    approval["strict_preflight_sha256"] = _sha_json(original)
    path.write_text(json.dumps(approval), encoding="utf-8")
    paths = {}
    loaded = {}
    for model_key, model_name in (("strict_0_6b", "Qwen/Qwen3-0.6B"),
                                  ("comparison_0_8b", "Qwen/Qwen3.5-0.8B")):
        paths[model_key] = {}
        loaded[model_key] = {group: {"manifest": {"execution_by_route": {}}}
                             for group in ("finetuned", "finetuned_rag")}
        for route in ("direct", "layered"):
            preflight = {**original, "comparison_budget_identity": _sha_json(approval),
                         "comparison_budget_version": approval["version"],
                         "comparison_budget_sha256": hashlib.sha256(
                             path.read_bytes()).hexdigest(),
                         "baseline_comparison_sha256": approval["comparison_sha256"],
                         "t23_pair_scope": "PINNED_0_6B_ROUTE_IN_SAME_APPROVAL"}
            if model_key == "comparison_0_8b":
                preflight.pop("t23_pair_scope")
                preflight["model"] = {"repo": model_name, "revision": "comparison-rev"}
                preflight["tokenizer"] = {"revision": "comparison-tok"}
                preflight["reference_t15_preflight_sha256"] = _sha_json(original)
            target = tmp_path / model_key / route
            target.mkdir(parents=True)
            adapter_dir = target / "adapter"
            adapter_dir.mkdir()
            adapter_weight = adapter_dir / "adapter_model.safetensors"
            save_file({"layer.lora_A.weight": np.ones((1, 1), dtype=np.float32),
                       "layer.lora_B.weight": np.ones((1, 1), dtype=np.float32)},
                      adapter_weight)
            adapter_config = adapter_dir / "adapter_config.json"
            adapter_config.write_text(json.dumps({"peft_type": "LORA", "task_type": "CAUSAL_LM",
                "r": config.rank, "base_model_name_or_path": model_name}))
            curve = target / "training-curve.json"
            curve.write_text(json.dumps({"format": "t15-training-curve-1",
                                         "history": [{"loss": 1.0}, {"eval_loss": 1.2}]}))
            pilot_path = target / "pilot-run-manifest.json"
            adapter_sha = hashlib.sha256(adapter_weight.read_bytes()).hexdigest()
            pilot = {"real_model_training": True, "execution_scope": "FULL_PILOT",
                     "route": route, "preflight": preflight,
                     "preflight_sha256": _sha_report(preflight),
                     "elapsed_seconds": 10, "spent_usd": 0.1,
                     "peak_gpu_memory_bytes": 100,
                     "train_rows": 2000, "validation_rows": 1,
                     "test_or_gold_used_for_tuning": False,
                     "trainer": {"adapter_model_sha256": adapter_sha,
                         "adapter_config_sha256": hashlib.sha256(
                             adapter_config.read_bytes()).hexdigest(),
                         "training_curve_sha256": hashlib.sha256(curve.read_bytes()).hexdigest(),
                         "reload_binding": {"adapter_model_sha256": adapter_sha,
                             "model_revision": preflight["model"]["revision"],
                             "tokenizer_sha256": _sha_report(preflight["tokenizer"]),
                             "prompt_token_ids_sha256": "a" * 64,
                             "validation_sample_id": None},
                         "reload_generated_tokens": [1],
                         "reload_smoke_only_not_quality": True}}
            pilot_path.write_text(json.dumps(pilot), encoding="utf-8")
            (target / "pilot-budget-state.json").write_text(json.dumps({
                "format": "t15-budget-state-1", "preflight_sha256": _sha_report(preflight),
                "elapsed_seconds": 9, "spent_usd": 0.09, "peak_gpu_memory_bytes": 99}))
            paths[model_key][route] = pilot_path
            model_tag = "0.6b" if model_key == "strict_0_6b" else "0.8b"
            receipt = path.parent / ".t23-trials" / (
                f"{_sha_json(approval)}-{model_tag}-{route}.json")
            receipt.parent.mkdir(exist_ok=True)
            receipt.write_text(json.dumps({"target": str(target.resolve()),
                "preflight_sha256": _sha_json(preflight), "route": route,
                "model": model_name}), encoding="utf-8")
            for group in ("finetuned", "finetuned_rag"):
                loaded[model_key][group]["manifest"]["execution_by_route"][route] = {
                    "pilot_manifest_sha256": hashlib.sha256(
                        pilot_path.read_bytes()).hexdigest(),
                    "adapter_sha256": adapter_sha,
                    "adapter_config_sha256": hashlib.sha256(
                        adapter_config.read_bytes()).hexdigest()}
    return path, paths, loaded


def test_matrix_receipts_bind_all_four_actual_pilot_manifests(tmp_path):
    path, paths, loaded = _complete_trials(tmp_path)
    evidence = _verified_trials(path, paths, loaded)
    assert evidence["actual_totals"]["strict_0_6b"]["elapsed_seconds"] == 20
    pilot = json.loads(paths["comparison_0_8b"]["layered"].read_text())
    pilot["trainer"]["adapter_model_sha256"] = "different-adapter"
    paths["comparison_0_8b"]["layered"].write_text(json.dumps(pilot))
    with pytest.raises(ValueError, match="adapter or training curve"):
        _verified_trials(path, paths, loaded)


@pytest.mark.parametrize("artifact", ["adapter_bytes", "curve", "reload", "budget_state"])
def test_matrix_rejects_self_asserted_training_without_artifact_evidence(tmp_path, artifact):
    path, paths, loaded = _complete_trials(tmp_path)
    target = paths["comparison_0_8b"]["direct"].parent
    manifest_path = paths["comparison_0_8b"]["direct"]
    pilot = json.loads(manifest_path.read_text())
    if artifact == "adapter_bytes":
        (target / "adapter/adapter_model.safetensors").write_bytes(b"not-safetensors")
        pilot["trainer"]["adapter_model_sha256"] = hashlib.sha256(
            (target / "adapter/adapter_model.safetensors").read_bytes()).hexdigest()
    elif artifact == "curve":
        curve = target / "training-curve.json"
        curve.write_text(json.dumps({"format": "t15-training-curve-1", "history": []}))
        pilot["trainer"]["training_curve_sha256"] = hashlib.sha256(
            curve.read_bytes()).hexdigest()
    elif artifact == "reload":
        pilot["trainer"]["reload_binding"] = {"prompt_token_ids_sha256": "a" * 64}
    else:
        (target / "pilot-budget-state.json").unlink()
    manifest_path.write_text(json.dumps(pilot))
    with pytest.raises((ValueError, OSError)):
        _verified_trials(path, paths, loaded)
