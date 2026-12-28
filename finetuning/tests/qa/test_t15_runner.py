"""Independent T15 guarded-runner checks using Toy engines only; never optimize a model."""

import hashlib
import json
from pathlib import Path

import pytest

from recipe_distillation.pilot_runner import (
    CHECKPOINT_FILES,
    BudgetMonitor,
    _sha_report,
    run_pilot,
    write_checkpoint_manifest,
)
from recipe_distillation.pilot_training import PilotConfig, trainer_configuration

ROOT = Path(__file__).resolve().parents[2]


class TinyTokenizer:
    eos_token_id = 99
    pad_token_id = 0

    def apply_chat_template(self, chat, *, add_generation_prompt, **_kwargs):
        prefix = [1, *chat[0]["content"].encode(), 2, *chat[1]["content"].encode(), 3]
        if add_generation_prompt:
            return prefix
        return [*prefix, *chat[2]["content"].encode(), self.eos_token_id, 10]

    def __call__(self, text, **_kwargs):
        return {"input_ids": list(text.encode())}


def _config():
    return PilotConfig.model_validate_json((ROOT / "configs/t15-pilot-v1.json").read_text())


def _toy_resume_fixture(tmp_path, *, ledger_elapsed, ledger_spent, ledger_peak=0):
    config = _config()
    output_root = tmp_path / "runs"
    target = output_root / "qa-run"
    checkpoint = target / "checkpoint-1"
    checkpoint.mkdir(parents=True)
    for name in CHECKPOINT_FILES:
        (checkpoint / name).write_bytes(name.encode())
    pack = tmp_path / "direct"
    pack.mkdir()
    files = {}
    for split in ("train", "validation"):
        row = {"messages": [{"role": "system", "content": "system"},
                            {"role": "user", "content": split},
                            {"role": "assistant", "content": "{}"}]}
        data = (json.dumps(row) + "\n").encode()
        (pack / f"{split}.jsonl").write_bytes(data)
        files[f"{split}.jsonl"] = {"count": 1, "sha256": hashlib.sha256(data).hexdigest()}
    manifest_bytes = json.dumps({"files": files}).encode()
    (pack / "manifest.json").write_bytes(manifest_bytes)
    report = {"pilot_version": config.pilot_version, "config": config.model_dump(),
              "hourly_rate_usd": 1.0, "tokenizer": {"toy": True},
              "pack_manifest_sha256": {"direct": hashlib.sha256(manifest_bytes).hexdigest()},
              "readiness": "PRECHECK_ONLY_NO_TRAINING"}
    checkpoint_monitor = BudgetMonitor(report, elapsed_seconds=100, spent_usd=0.1,
                                       clock=lambda: 0.0)
    write_checkpoint_manifest(checkpoint, report, checkpoint_monitor, 1)
    (target / "pilot-budget-state.json").write_text(json.dumps({
        "format": "t15-budget-state-1", "preflight_sha256": _sha_report(report),
        "elapsed_seconds": ledger_elapsed, "spent_usd": ledger_spent,
        "peak_gpu_memory_bytes": ledger_peak,
    }))
    started = []

    class ToyEngine:
        def __init__(self, *_args):
            started.append("engine")

        def train(self, train, validation, monitor, _report, resume_dir):
            assert len(train) == len(validation) == 1 and resume_dir == checkpoint
            assert train[0]["labels"][0] == -100
            monitor.check(loss=0.1, gpu_bytes=100)
            return {"toy_only": True}

    kwargs = {"pack_dirs": {"direct": pack, "layered": tmp_path / "layered"},
              "gold_dir": tmp_path / "gold", "baseline_dir": tmp_path / "baseline",
              "tokenizer_dir": tmp_path / "tokenizer", "environment": tmp_path / "environment",
              "budget_file": tmp_path / "budget", "config": config, "route": "direct",
              "output_root": output_root, "version": "qa-run", "resume_dir": checkpoint,
              "preflight_fn": lambda *_: report,
              "tokenizer_loader": lambda *_: (TinyTokenizer(), {"toy": True}),
              "engine_factory": ToyEngine, "clock": lambda: 0.0}
    return kwargs, started


def test_missing_gold_stops_before_engine_or_version_directory(tmp_path):
    constructed = []

    class SpyEngine:
        def __init__(self, *_args):
            constructed.append(True)

    with pytest.raises(ValueError, match="T10 frozen gold manifest is absent"):
        run_pilot(pack_dirs={"direct": tmp_path / "direct", "layered": tmp_path / "layered"},
                  gold_dir=tmp_path / "gold", baseline_dir=tmp_path / "baseline",
                  tokenizer_dir=tmp_path / "tokenizer", environment=ROOT / "environment.json",
                  budget_file=tmp_path / "budget", config=_config(), route="direct",
                  output_root=tmp_path / "runs", version="qa-run", engine_factory=SpyEngine)
    assert constructed == []
    assert not (tmp_path / "runs").exists()


def test_native_trainer_config_exposes_nonfinite_step_loss_to_guard(tmp_path):
    args, _adapter = trainer_configuration(_config(), tmp_path / "native", fp16=True)
    assert args.logging_nan_inf_filter is False
    assert args.logging_steps == 1
    assert args.per_device_train_batch_size == 1
    assert args.per_device_eval_batch_size == 1
    assert args.gradient_accumulation_steps == 8


def test_resume_rejects_nonfinite_persisted_budget_before_engine(tmp_path):
    kwargs, started = _toy_resume_fixture(tmp_path, ledger_elapsed=float("nan"),
                                          ledger_spent=float("nan"))
    with pytest.raises(ValueError, match="budget|finite|ledger"):
        run_pilot(**kwargs)
    assert started == []


@pytest.mark.parametrize("elapsed,spent", [
    (float("inf"), 0.2),
    (150.0, float("-inf")),
    (True, 0.2),
    (150.0, -0.1),
])
def test_resume_rejects_invalid_hot_budget_types_and_values_before_engine(
    tmp_path, elapsed, spent,
):
    kwargs, started = _toy_resume_fixture(tmp_path, ledger_elapsed=elapsed,
                                          ledger_spent=spent)
    with pytest.raises(ValueError, match="finite|nonnegative"):
        run_pilot(**kwargs)
    assert started == []


def test_resume_preserves_prior_peak_gpu_usage_in_final_manifest(tmp_path):
    kwargs, started = _toy_resume_fixture(tmp_path, ledger_elapsed=150.0,
                                          ledger_spent=0.2, ledger_peak=1000)
    result = run_pilot(**kwargs)
    assert started == ["engine"]
    assert result["peak_gpu_memory_bytes"] >= 1000


def test_engine_error_persists_elapsed_budget_before_next_resume(tmp_path):
    kwargs, _started = _toy_resume_fixture(tmp_path, ledger_elapsed=150.0,
                                           ledger_spent=0.2)
    current = [0.0]
    kwargs["clock"] = lambda: current[0]

    class FailingToyEngine:
        def __init__(self, *_args):
            pass

        def train(self, *_args):
            current[0] = 30.0
            raise RuntimeError("synthetic engine failure before first step callback")

    kwargs["engine_factory"] = FailingToyEngine
    with pytest.raises(RuntimeError, match="synthetic engine failure"):
        run_pilot(**kwargs)
    state = json.loads((tmp_path / "runs/qa-run/pilot-budget-state.json").read_text())
    assert state["elapsed_seconds"] >= 180.0
    assert state["spent_usd"] >= 0.2 + 30 / 3600


def test_constructor_error_also_persists_elapsed_budget_and_original_error(tmp_path):
    kwargs, _started = _toy_resume_fixture(tmp_path, ledger_elapsed=150.0,
                                           ledger_spent=0.2)
    current = [0.0]
    kwargs["clock"] = lambda: current[0]

    class FailingConstructor:
        def __init__(self, *_args):
            current[0] = 25.0
            raise RuntimeError("synthetic constructor failure")

    kwargs["engine_factory"] = FailingConstructor
    with pytest.raises(RuntimeError, match="synthetic constructor failure"):
        run_pilot(**kwargs)
    state = json.loads((tmp_path / "runs/qa-run/pilot-budget-state.json").read_text())
    assert state["elapsed_seconds"] >= 175.0
    assert state["spent_usd"] >= 0.2 + 25 / 3600


def test_invalid_failure_clock_preserves_original_error_without_writing_bad_budget(tmp_path):
    kwargs, _started = _toy_resume_fixture(tmp_path, ledger_elapsed=150.0,
                                           ledger_spent=0.2)
    current = [0.0]
    kwargs["clock"] = lambda: current[0]

    class BadClockEngine:
        def __init__(self, *_args):
            pass

        def train(self, *_args):
            current[0] = float("nan")
            raise RuntimeError("original synthetic failure")

    kwargs["engine_factory"] = BadClockEngine
    with pytest.raises(RuntimeError, match="original synthetic failure"):
        run_pilot(**kwargs)
    state = json.loads((tmp_path / "runs/qa-run/pilot-budget-state.json").read_text())
    assert state["elapsed_seconds"] == 150.0
    assert state["spent_usd"] == 0.2
