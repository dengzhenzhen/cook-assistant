"""Independent T23 four-route approval boundaries; all pilots are self-authored."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from safetensors.numpy import save_file

from recipe_distillation.pilot_runner import _sha_report
from recipe_distillation.pilot_training import PilotConfig
from recipe_distillation.t23_matrix import _verified_trials
from recipe_distillation.t23_pilot import _reserve_full_pilot, _sha_json


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _four_declared_pilots(tmp_path, *, complete=True):
    config = PilotConfig.model_validate_json((Path(__file__).resolve().parents[2] /
                                              "configs/t15-pilot-v1.json").read_text())
    approval_path = tmp_path / "approval.json"
    strict = {"pilot_version": "t15-pilot-1.0", "model": {"repo": "Qwen/Qwen3-0.6B",
              "revision": "strict-rev"}, "tokenizer": {"revision": "strict-tokenizer"},
              "pack_manifest_sha256": {"direct": "pack-d", "layered": "pack-l"},
              "gold_manifest_sha256": "gold", "prompt_sha256": "prompt",
              "response_schema_sha256": "schema", "rules_sha256": "rules",
              "config": config.model_dump(), "budget_sha256": "t15-budget"}
    approval = {"version": "t23-stage2-budget-3", "status": "frozen_before_training",
                "approved_by": "self-authored-qa", "approved_at": "2026-12-01T00:00:00Z",
                "approval_path": str(approval_path.resolve()),
                "strict_preflight_sha256": _sha_json(strict),
                "comparison_sha256": "comparison", "qwen35_profile_sha256": "profile",
                "pack_manifest_sha256": strict["pack_manifest_sha256"],
                "routes": ["direct", "layered"], "max_trials_per_model": 2,
                "max_trials_per_route": 1,
                "max_runtime_seconds_per_route": config.max_runtime_seconds,
                "max_spend_usd_per_route": config.max_spend_usd,
                "max_total_runtime_seconds_per_model": 2 * config.max_runtime_seconds,
                "max_total_spend_usd_per_model": 2 * config.max_spend_usd}
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    identity = _sha_json(approval)
    paths, loaded = {}, {}
    for model_key, repo, tag in (("strict_0_6b", "Qwen/Qwen3-0.6B", "0.6b"),
                                 ("comparison_0_8b", "Qwen/Qwen3.5-0.8B", "0.8b")):
        paths[model_key] = {}
        executions = {}
        for route in ("direct", "layered"):
            preflight = {**strict, "comparison_budget_identity": identity,
                         "comparison_budget_version": approval["version"],
                         "comparison_budget_sha256": _sha(approval_path),
                         "baseline_comparison_sha256": approval["comparison_sha256"]}
            if model_key == "strict_0_6b":
                preflight["t23_pair_scope"] = "PINNED_0_6B_ROUTE_IN_SAME_APPROVAL"
            else:
                preflight["model"] = {"repo": repo, "revision": "comparison-rev"}
                preflight["tokenizer"] = {"revision": "comparison-tokenizer"}
                preflight["reference_t15_preflight_sha256"] = _sha_json(strict)
            target = tmp_path / model_key / route
            target.mkdir(parents=True)
            trainer = {"adapter_model_sha256": f"self-authored-{model_key}-{route}"}
            if complete:
                adapter_dir = target / "adapter"
                adapter_dir.mkdir()
                weight = adapter_dir / "adapter_model.safetensors"
                save_file({"layer.lora_A.weight": np.ones((1, 1), dtype=np.float32),
                           "layer.lora_B.weight": np.ones((1, 1), dtype=np.float32)}, weight)
                adapter_config = adapter_dir / "adapter_config.json"
                adapter_config.write_text(json.dumps({"peft_type": "LORA",
                    "task_type": "CAUSAL_LM", "r": config.rank,
                    "base_model_name_or_path": repo}))
                curve = target / "training-curve.json"
                curve.write_text(json.dumps({"format": "t15-training-curve-1",
                                             "history": [{"loss": 1.0}, {"eval_loss": 1.1}]}))
                trainer = {"adapter_model_sha256": _sha(weight),
                           "adapter_config_sha256": _sha(adapter_config),
                           "training_curve_sha256": _sha(curve),
                           "reload_binding": {"adapter_model_sha256": _sha(weight),
                               "model_revision": preflight["model"]["revision"],
                               "tokenizer_sha256": _sha_report(preflight["tokenizer"]),
                               "prompt_token_ids_sha256": "a" * 64,
                               "validation_sample_id": None},
                           "reload_generated_tokens": [1],
                           "reload_smoke_only_not_quality": True}
            pilot_path = target / "pilot-run-manifest.json"
            pilot = {
                "real_model_training": True, "execution_scope": "FULL_PILOT",
                "route": route, "preflight": preflight,
                "preflight_sha256": _sha_report(preflight), "elapsed_seconds": 10,
                "spent_usd": 0.1, "trainer": trainer}
            if complete:
                pilot.update({"peak_gpu_memory_bytes": 100, "train_rows": 2000,
                              "validation_rows": 1, "test_or_gold_used_for_tuning": False})
                (target / "pilot-budget-state.json").write_text(json.dumps({
                    "format": "t15-budget-state-1", "preflight_sha256": _sha_report(preflight),
                    "elapsed_seconds": 9, "spent_usd": 0.09,
                    "peak_gpu_memory_bytes": 99}))
            pilot_path.write_text(json.dumps(pilot))
            paths[model_key][route] = pilot_path
            with _reserve_full_pilot(approval_path, preflight, target, None, route=route):
                pass
            executions[route] = {"pilot_manifest_sha256": _sha(pilot_path),
                                 "adapter_sha256": trainer["adapter_model_sha256"],
                                 "adapter_config_sha256": trainer.get("adapter_config_sha256")}
        loaded[model_key] = {group: {"manifest": {"execution_by_route": executions}}
                             for group in ("finetuned", "finetuned_rag")}
    return approval_path, paths, loaded


def test_one_v3_approval_can_reserve_four_distinct_model_route_trials(tmp_path):
    approval, paths, loaded = _four_declared_pilots(tmp_path)
    assert len(list((approval.parent / ".t23-trials").glob("*.json"))) == 4
    evidence = _verified_trials(approval, paths, loaded)
    assert set(evidence["trial_receipts"]) == {"strict_0_6b", "comparison_0_8b"}
    duplicate = paths["comparison_0_8b"]["direct"].parent / "second-version"
    report = json.loads(paths["comparison_0_8b"]["direct"].read_text())["preflight"]
    with pytest.raises(ValueError, match="already reserved"):
        with _reserve_full_pilot(approval, report, duplicate, None, route="direct"):
            pytest.fail("second 0.8B direct trial admitted")


@pytest.mark.parametrize("change,expected", [
    ({"comparison_budget_identity": "different-approval"}, "frozen comparison approval"),
    ({"spent_usd": float("nan")}, "hot budget ledger"),
])
def test_matrix_rejects_cross_approval_or_nonfinite_pilot_spend(tmp_path, change, expected):
    approval, paths, loaded = _four_declared_pilots(tmp_path)
    pilot_path = paths["comparison_0_8b"]["layered"]
    pilot = json.loads(pilot_path.read_text())
    if "comparison_budget_identity" in change:
        pilot["preflight"]["comparison_budget_identity"] = change[
            "comparison_budget_identity"]
        pilot["preflight_sha256"] = _sha_report(pilot["preflight"])
        ledger_path = pilot_path.parent / "pilot-budget-state.json"
        ledger = json.loads(ledger_path.read_text())
        ledger["preflight_sha256"] = pilot["preflight_sha256"]
        ledger_path.write_text(json.dumps(ledger))
    else:
        pilot.update(change)
    pilot_path.write_text(json.dumps(pilot))
    for group in ("finetuned", "finetuned_rag"):
        loaded["comparison_0_8b"][group]["manifest"]["execution_by_route"][
            "layered"]["pilot_manifest_sha256"] = _sha(pilot_path)
    with pytest.raises(ValueError, match=expected):
        _verified_trials(approval, paths, loaded)


def test_matrix_rejects_four_pilots_without_training_curve_or_adapter_reload(tmp_path):
    approval, paths, loaded = _four_declared_pilots(tmp_path, complete=False)
    for model_paths in paths.values():
        for pilot_path in model_paths.values():
            pilot = json.loads(pilot_path.read_text())
            assert "training_curve_sha256" not in pilot["trainer"]
            assert "reload_binding" not in pilot["trainer"]
            assert not (pilot_path.parent / "training-curve.json").exists()
    with pytest.raises(ValueError, match="training|reload|complete"):
        _verified_trials(approval, paths, loaded)
