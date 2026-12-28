"""Architecture-independent evidence checks for completed T15/T23 LoRA pilots."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .pilot_runner import _sha_report
from .pilot_training import _file_sha


def _finite_nonnegative(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def verify_real_pilot_artifacts(pilot_path: Path, *, route: str, model: str) -> dict:
    """Check persisted adapter, curve, reload and hot ledger, without certifying human identity."""
    pilot = json.loads(pilot_path.read_text(encoding="utf-8"))
    preflight = pilot.get("preflight")
    trainer = pilot.get("trainer")
    if (not isinstance(preflight, dict) or not isinstance(trainer, dict) or
            pilot.get("real_model_training") is not True or
            pilot.get("execution_scope") != "FULL_PILOT" or pilot.get("route") != route or
            pilot.get("test_or_gold_used_for_tuning") is not False or
            pilot.get("preflight_sha256") != _sha_report(preflight) or
            preflight.get("model", {}).get("repo") != model or
            type(pilot.get("train_rows")) is not int or pilot["train_rows"] < 2000 or
            type(pilot.get("validation_rows")) is not int or pilot["validation_rows"] < 1):
        raise ValueError("T23 full pilot record is incomplete")
    adapter_dir = pilot_path.parent / "adapter"
    adapter_path = adapter_dir / "adapter_model.safetensors"
    config_path = adapter_dir / "adapter_config.json"
    curve_path = pilot_path.parent / "training-curve.json"
    ledger_path = pilot_path.parent / "pilot-budget-state.json"
    if (trainer.get("adapter_model_sha256") != _file_sha(adapter_path) or
            trainer.get("adapter_config_sha256") != _file_sha(config_path) or
            trainer.get("training_curve_sha256") != _file_sha(curve_path)):
        raise ValueError("T23 adapter or training curve differs from pilot manifest")
    adapter = json.loads(config_path.read_text(encoding="utf-8"))
    if (adapter.get("peft_type") != "LORA" or adapter.get("task_type") != "CAUSAL_LM" or
            adapter.get("r") != preflight.get("config", {}).get("rank") or
            not isinstance(adapter.get("base_model_name_or_path"), str) or
            not adapter["base_model_name_or_path"]):
        raise ValueError("T23 LoRA adapter configuration is incomplete")
    try:
        from safetensors import safe_open

        with safe_open(adapter_path, framework="np") as tensors:
            names = list(tensors.keys())
            if (not any("lora_A" in name for name in names) or
                    not any("lora_B" in name for name in names) or
                    any(not all(dimension > 0 for dimension in tensors.get_slice(
                        name).get_shape()) for name in names)):
                raise ValueError("T23 LoRA tensor names or dimensions are incomplete")
    except Exception as error:
        raise ValueError("T23 adapter is not complete safetensors") from error
    curve = json.loads(curve_path.read_text(encoding="utf-8"))
    history = curve.get("history")
    if (curve.get("format") != "t15-training-curve-1" or
            not isinstance(history, list) or not history or
            any(not isinstance(row, dict) or any(type(value) is float and not math.isfinite(value)
                                                  for value in row.values()) for row in history) or
            any(not any(_finite_nonnegative(row.get(name)) for row in history)
                for name in ("loss", "eval_loss"))):
        raise ValueError("T23 finite training and validation curves are absent")
    reload = trainer.get("reload_binding")
    tokens = trainer.get("reload_generated_tokens")
    if (not isinstance(reload, dict) or
            reload.get("adapter_model_sha256") != trainer["adapter_model_sha256"] or
            reload.get("model_revision") != preflight["model"].get("revision") or
            reload.get("tokenizer_sha256") != _sha_report(preflight.get("tokenizer")) or
            not isinstance(reload.get("prompt_token_ids_sha256"), str) or
            not re.fullmatch(r"[0-9a-f]{64}", reload["prompt_token_ids_sha256"]) or
            reload.get("validation_sample_id") is not None or
            not isinstance(tokens, list) or not tokens or
            any(type(token) is not int or token < 0 for token in tokens) or
            trainer.get("reload_smoke_only_not_quality") is not True):
        raise ValueError("T23 adapter reload record is not bound to its model and prompt")
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    if (ledger.get("format") != "t15-budget-state-1" or
            ledger.get("preflight_sha256") != pilot["preflight_sha256"] or
            type(ledger.get("peak_gpu_memory_bytes")) is not int or
            ledger["peak_gpu_memory_bytes"] < 0 or
            type(pilot.get("peak_gpu_memory_bytes")) is not int or
            pilot["peak_gpu_memory_bytes"] < ledger["peak_gpu_memory_bytes"] or
            any(not _finite_nonnegative(ledger.get(metric)) or
                not _finite_nonnegative(pilot.get(metric)) or
                ledger[metric] > pilot[metric] for metric in ("elapsed_seconds", "spent_usd"))):
        raise ValueError("T23 hot budget ledger is absent or inconsistent")
    return {"adapter_model_sha256": trainer["adapter_model_sha256"],
            "adapter_config_sha256": trainer["adapter_config_sha256"],
            "training_curve_sha256": trainer["training_curve_sha256"],
            "budget_state_sha256": _file_sha(ledger_path)}
