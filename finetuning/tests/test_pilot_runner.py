"""Toy-injected T15 control-flow tests; never start real optimizer or claim training."""

import hashlib
import json
from pathlib import Path

import pytest

from recipe_distillation.pilot_runner import (
    CHECKPOINT_FILES,
    BudgetMonitor,
    TinySmokeConfig,
    _budget_state,
    _prior_smoke_sha,
    _sha_report,
    run_pilot,
    verify_checkpoint,
    write_checkpoint_manifest,
)
from recipe_distillation.pilot_training import PilotConfig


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


def config():
    root = Path(__file__).resolve().parents[1]
    return PilotConfig.model_validate_json((root / "configs/t15-pilot-v1.json").read_text())


def report(settings):
    return {"pilot_version": settings.pilot_version, "config": settings.model_dump(),
            "effective_train_batch_per_device": (settings.train_microbatch_size *
                                                  settings.gradient_accumulation_steps),
            "hourly_rate_usd": 1.0, "tokenizer": {"toy": True},
            "pack_manifest_sha256": {}, "readiness": "PRECHECK_ONLY_NO_TRAINING"}


def test_budget_monitor_rejects_nonfinite_loss_and_stops_on_time_cost_memory():
    now = [0.0]
    settings = config()
    state = BudgetMonitor(report(settings), clock=lambda: now[0])
    assert state.check(loss=0.2, gpu_bytes=100)
    with pytest.raises(ValueError, match="nonfinite"):
        state.check(loss=float("nan"))
    with pytest.raises(ValueError, match="memory"):
        state.check(gpu_bytes=settings.max_gpu_memory_bytes + 1)
    now[0] = settings.max_runtime_seconds
    assert not state.check() and state.exhausted


def test_checkpoint_records_full_state_atomically_and_rejects_mutation(tmp_path):
    settings = config()
    state = report(settings)
    monitor = BudgetMonitor(state, clock=lambda: 0.0)
    directory = tmp_path / "checkpoint-3"
    directory.mkdir()
    for name in (*CHECKPOINT_FILES, "scaler.pt"):
        (directory / name).write_bytes(name.encode())
    manifest = write_checkpoint_manifest(directory, state, monitor, 3)
    assert json.loads(manifest.read_text())["effective_train_batch_per_device"] == 8
    assert verify_checkpoint(directory, state) == (0.0, 0.0)
    assert "scaler.pt" in json.loads(manifest.read_text())["files"]
    changed = {**state, "effective_train_batch_per_device": 16}
    with pytest.raises(ValueError, match="different pinned inputs"):
        verify_checkpoint(directory, changed)
    with pytest.raises(FileExistsError):
        write_checkpoint_manifest(directory, state, monitor, 3)
    (directory / "optimizer.pt").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_checkpoint(directory, state)


def test_budget_ledger_persists_spend_between_checkpoint_and_restart(tmp_path):
    settings = config()
    state = report(settings)
    clock = [0.0]
    ledger = tmp_path / "pilot-budget-state.json"
    monitor = BudgetMonitor(state, clock=lambda: clock[0],
                            sink=lambda elapsed, spent, peak: _budget_state(
                                ledger, state, elapsed, spent, peak))
    clock[0] = 300.0
    assert monitor.check()
    saved = json.loads(ledger.read_text())
    assert saved["elapsed_seconds"] == 300.0
    assert saved["spent_usd"] == pytest.approx(1 / 12)
    restarted = BudgetMonitor(state, elapsed_seconds=saved["elapsed_seconds"],
                              spent_usd=saved["spent_usd"], clock=lambda: 0.0)
    assert restarted.totals() == (300.0, pytest.approx(1 / 12))
    with pytest.raises(ValueError, match="finite"):
        BudgetMonitor(state, elapsed_seconds=float("nan"))


def _self_authored_resume(tmp_path, ledger):
    settings = config()
    state = report(settings)
    root = tmp_path / "runs"
    target = root / "fixture"
    checkpoint = target / "checkpoint-1"
    checkpoint.mkdir(parents=True)
    for name in CHECKPOINT_FILES:
        (checkpoint / name).write_bytes(name.encode())
    checkpoint_monitor = BudgetMonitor(state, elapsed_seconds=100, spent_usd=0.1,
                                       peak_gpu_bytes=500, clock=lambda: 0.0)
    write_checkpoint_manifest(checkpoint, state, checkpoint_monitor, 1)
    (target / "pilot-budget-state.json").write_text(json.dumps({
        "format": "t15-budget-state-1", "preflight_sha256": _sha_report(state),
        **ledger}), encoding="utf-8")
    pack = tmp_path / "direct"
    pack.mkdir()
    files = {}
    for split in ("train", "validation"):
        row = {"messages": [{"role": "system", "content": "s"},
                            {"role": "user", "content": split},
                            {"role": "assistant", "content": "ok"}]}
        data = (json.dumps(row) + "\n").encode()
        (pack / f"{split}.jsonl").write_bytes(data)
        files[f"{split}.jsonl"] = {"sha256": hashlib.sha256(data).hexdigest(), "count": 1}
    manifest = json.dumps({"files": files}).encode()
    (pack / "manifest.json").write_bytes(manifest)
    state["pack_manifest_sha256"] = {"direct": hashlib.sha256(manifest).hexdigest()}
    # Rebind the checkpoint to the final synthetic preflight shape.
    checkpoint_monitor = BudgetMonitor(state, elapsed_seconds=100, spent_usd=0.1,
                                       peak_gpu_bytes=500, clock=lambda: 0.0)
    (checkpoint / "pilot-checkpoint-manifest.json").unlink()
    write_checkpoint_manifest(checkpoint, state, checkpoint_monitor, 1)
    budget_path = target / "pilot-budget-state.json"
    budget = json.loads(budget_path.read_text())
    budget["preflight_sha256"] = _sha_report(state)
    budget_path.write_text(json.dumps(budget), encoding="utf-8")
    started = []

    class ToyEngine:
        def __init__(self, *_args):
            started.append(True)

        def train(self, _train, _validation, monitor, _report, _resume):
            monitor.check(loss=0.1, gpu_bytes=100)
            return {"toy_only": True}

    args = {"pack_dirs": {"direct": pack, "layered": tmp_path / "layered"},
            "gold_dir": tmp_path / "gold", "baseline_dir": tmp_path / "baseline",
            "tokenizer_dir": tmp_path / "tokenizer", "environment": tmp_path / "environment",
            "budget_file": tmp_path / "budget", "config": settings, "route": "direct",
            "output_root": root, "version": "fixture", "resume_dir": checkpoint,
            "preflight_fn": lambda *_: state,
            "tokenizer_loader": lambda *_: (TinyTokenizer(), {"toy": True}),
            "engine_factory": ToyEngine, "clock": lambda: 0.0}
    return args, started


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), -1, True, "0"])
def test_resume_rejects_invalid_accumulated_ledger_before_engine(tmp_path, invalid):
    args, started = _self_authored_resume(tmp_path, {
        "elapsed_seconds": invalid, "spent_usd": 0.2, "peak_gpu_memory_bytes": 1000})
    with pytest.raises(ValueError, match="finite|budget"):
        run_pilot(**args)
    assert started == []


def test_resume_keeps_peak_memory_from_checkpoint_and_hot_ledger(tmp_path):
    args, started = _self_authored_resume(tmp_path, {
        "elapsed_seconds": 150, "spent_usd": 0.2, "peak_gpu_memory_bytes": 1000})
    result = run_pilot(**args)
    assert started == [True]
    assert result["peak_gpu_memory_bytes"] == 1000


def test_failed_engine_persists_elapsed_budget_without_hiding_error(tmp_path):
    args, _started = _self_authored_resume(tmp_path, {
        "elapsed_seconds": 150, "spent_usd": 0.2, "peak_gpu_memory_bytes": 500})
    clock = [0.0]
    args["clock"] = lambda: clock[0]

    class FailingEngine:
        def __init__(self, *_args):
            pass

        def train(self, *_args):
            clock[0] = 30.0
            raise RuntimeError("synthetic failure before first callback")

    args["engine_factory"] = FailingEngine
    with pytest.raises(RuntimeError, match="synthetic failure"):
        run_pilot(**args)
    ledger = json.loads((tmp_path / "runs/fixture/pilot-budget-state.json").read_text())
    assert ledger["elapsed_seconds"] >= 180
    assert ledger["spent_usd"] >= 0.2 + 30 / 3600


def test_preflight_blocks_engine_and_toy_flow_uses_only_train_validation(tmp_path):
    settings = config()
    target = tmp_path / "runs"
    started = []

    class ToyEngine:
        def __init__(self, *_args):
            started.append("engine")

        def train(self, train, validation, monitor, _report, resume):
            assert len(train) == len(validation) == 1 and resume is None
            assert train[0]["labels"][0] == -100
            assert monitor.check(loss=0.1, gpu_bytes=128)
            return {"toy_only": True}

    args = {"pack_dirs": {"direct": tmp_path / "direct", "layered": tmp_path / "layered"},
            "gold_dir": tmp_path / "gold", "baseline_dir": tmp_path / "baseline",
            "tokenizer_dir": tmp_path / "tokenizer", "environment": tmp_path / "environment",
            "budget_file": tmp_path / "budget", "config": settings, "route": "direct",
            "output_root": target, "version": "self-authored", "engine_factory": ToyEngine,
            "clock": lambda: 0.0}

    def blocked(*_args):
        raise ValueError("Gold missing")

    with pytest.raises(ValueError, match="Gold missing"):
        run_pilot(**args, preflight_fn=blocked)
    assert started == [] and not target.exists()

    pack = tmp_path / "direct"
    pack.mkdir()
    files = {}
    for split in ("train", "validation"):
        row = {"messages": [{"role": "system", "content": "s"},
                            {"role": "user", "content": "u"},
                            {"role": "assistant", "content": "ok"}]}
        data = (json.dumps(row) + "\n").encode()
        name = split + ".jsonl"
        (pack / name).write_bytes(data)
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "count": 1}
    manifest = json.dumps({"files": files}).encode()
    (pack / "manifest.json").write_bytes(manifest)
    state = report(settings)
    state["pack_manifest_sha256"] = {"direct": hashlib.sha256(manifest).hexdigest()}
    result = run_pilot(**args, preflight_fn=lambda *_: state,
                       tokenizer_loader=lambda *_: (TinyTokenizer(), {"toy": True}))
    assert result["trainer"] == {"toy_only": True}
    assert result["real_model_training"] is False
    assert result["effective_train_batch_per_device"] == 8
    assert (target / "self-authored" / "pilot-run-manifest.json").is_file()
    with pytest.raises(FileExistsError):
        run_pilot(**args, preflight_fn=lambda *_: state,
                  tokenizer_loader=lambda *_: (TinyTokenizer(), {"toy": True}))


def test_tiny_smoke_keeps_full_preflight_but_bounds_subset_and_marks_artifact(tmp_path):
    settings = config()
    smoke = TinySmokeConfig.model_validate_json((Path(__file__).resolve().parents[1] /
        "configs/t15-tiny-smoke-v1.json").read_text())
    for field, invalid in (("train_samples", 17), ("validation_samples", 0),
                           ("max_steps", 3), ("max_steps", True)):
        with pytest.raises(ValueError):
            TinySmokeConfig.model_validate({**smoke.model_dump(), field: invalid})
    pack = tmp_path / "direct"
    pack.mkdir()
    files = {}
    for split, count in (("train", 10), ("validation", 5)):
        rows = [{"sample_id": f"{split}-{index:02d}", "messages": [
            {"role": "system", "content": "s"}, {"role": "user", "content": str(index)},
            {"role": "assistant", "content": "ok"}]} for index in range(count)]
        data = ("".join(json.dumps(item) + "\n" for item in rows)).encode()
        (pack / f"{split}.jsonl").write_bytes(data)
        files[f"{split}.jsonl"] = {"sha256": hashlib.sha256(data).hexdigest(), "count": count}
    manifest = json.dumps({"files": files}).encode()
    (pack / "manifest.json").write_bytes(manifest)
    state = report(settings)
    state["model"] = {"revision": "self-authored-revision"}
    state["pack_manifest_sha256"] = {"direct": hashlib.sha256(manifest).hexdigest()}
    observed = []

    class TinyEngine:
        def __init__(self, *_args):
            observed.append("constructed")

        def train(self, train, validation, _monitor, checked, _resume):
            observed.append((len(train), len(validation), checked["smoke"]["max_steps"]))
            assert train[0]["labels"][0] == -100
            return {"toy_only": True}

    args = {"pack_dirs": {"direct": pack, "layered": tmp_path / "layered"},
            "gold_dir": tmp_path / "gold", "baseline_dir": tmp_path / "baseline",
            "tokenizer_dir": tmp_path / "tokenizer", "environment": tmp_path / "environment",
            "budget_file": tmp_path / "budget", "config": settings, "route": "direct",
            "output_root": tmp_path / "runs", "version": "tiny", "smoke": smoke,
            "preflight_fn": lambda *_: state,
            "tokenizer_loader": lambda *_: (TinyTokenizer(), {"toy": True}),
            "engine_factory": TinyEngine, "clock": lambda: 0.0}
    result = run_pilot(**args)
    assert observed == ["constructed", (8, 4, 1)]
    assert result["execution_scope"] == "ENGINEERING_SMOKE_NOT_FULL_PILOT"
    assert result["preflight"]["smoke_subset"]["train"] == [
        f"train-{index:02d}" for index in range(8)]
    assert (tmp_path / "runs/tiny/pilot-smoke-manifest.json").is_file()
    assert not (tmp_path / "runs/tiny/pilot-run-manifest.json").exists()
    with pytest.raises(ValueError, match="tiny-smoke manifest"):
        run_pilot(**{**args, "version": "full", "smoke": None, "engine_factory": None})
    with pytest.raises(ValueError, match="Toy-only"):
        _prior_smoke_sha(tmp_path / "runs/tiny/pilot-smoke-manifest.json", state, "direct")
    manifest_path = tmp_path / "runs/tiny/pilot-smoke-manifest.json"
    forged = json.loads(manifest_path.read_text())
    artifact = manifest_path.parent / "adapter/adapter_model.safetensors"
    artifact.parent.mkdir()
    artifact.write_bytes(b"arbitrary adapter bytes")
    adapter_config = artifact.parent / "adapter_config.json"
    adapter_config.write_text(json.dumps({"peft_type": "LORA", "task_type": "CAUSAL_LM",
                                          "r": settings.rank,
                                          "base_model_name_or_path": "self-authored base"}))
    curve = manifest_path.parent / "training-curve.json"
    curve.write_text(json.dumps({"format": "t15-training-curve-1", "history": []}))
    forged["real_model_training"] = True
    forged["trainer"] = {"adapter_model_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
                         "adapter_config_sha256": hashlib.sha256(
                             adapter_config.read_bytes()).hexdigest(),
                         "training_curve_sha256": hashlib.sha256(curve.read_bytes()).hexdigest(),
                         "reload_generated_tokens": [1]}
    manifest_path.write_text(json.dumps(forged))
    with pytest.raises(ValueError, match="safetensors"):
        _prior_smoke_sha(manifest_path, state, "direct")
    with pytest.raises(ValueError, match="Gold missing"):
        run_pilot(**{**args, "version": "blocked", "preflight_fn":
                     lambda *_: (_ for _ in ()).throw(ValueError("Gold missing"))})
    assert not (tmp_path / "runs/blocked").exists()


def test_self_authored_structural_smoke_proof_binds_adapter_curve_and_reload(tmp_path):
    torch = pytest.importorskip("torch")
    tensors = pytest.importorskip("safetensors.torch")
    settings = config()
    frozen = report(settings)
    frozen["model"] = {"revision": "self-authored-revision"}
    smoke = TinySmokeConfig(smoke_version="t15-tiny-smoke-1.0", train_samples=1,
                            validation_samples=1, max_steps=1)
    prior = {**frozen, "execution_scope": "ENGINEERING_SMOKE_NOT_FULL_PILOT",
             "smoke": smoke.model_dump(), "smoke_subset": {
                 "train": ["self-authored-train"], "validation": ["self-authored-validation"]},
             "smoke_reload_prompt_sha256": "a" * 64}
    adapter_dir = tmp_path / "adapter"
    adapter_dir.mkdir()
    adapter = adapter_dir / "adapter_model.safetensors"
    tensors.save_file({"base.model.q_proj.lora_A.weight": torch.ones((1, 1)),
                       "base.model.q_proj.lora_B.weight": torch.ones((1, 1))}, adapter)
    adapter_config = adapter_dir / "adapter_config.json"
    adapter_config.write_text(json.dumps({"peft_type": "LORA", "task_type": "CAUSAL_LM",
                                          "r": settings.rank,
                                          "base_model_name_or_path": "self-authored-base"}))
    curve = tmp_path / "training-curve.json"
    curve.write_text(json.dumps({"format": "t15-training-curve-1", "history": [
        {"step": 1, "loss": 0.5}, {"step": 1, "eval_loss": 0.4}]}))
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    trainer = {"adapter_model_sha256": digest(adapter),
               "adapter_config_sha256": digest(adapter_config),
               "training_curve_sha256": digest(curve), "reload_generated_tokens": [1],
               "reload_smoke_only_not_quality": True,
               "reload_binding": {"adapter_model_sha256": digest(adapter),
                                  "model_revision": frozen["model"]["revision"],
                                  "tokenizer_sha256": _sha_report(frozen["tokenizer"]),
                                  "prompt_token_ids_sha256": prior["smoke_reload_prompt_sha256"],
                                  "validation_sample_id": "self-authored-validation"}}
    manifest = tmp_path / "pilot-smoke-manifest.json"
    manifest.write_text(json.dumps({"preflight": prior, "preflight_sha256": _sha_report(prior),
                                    "execution_scope": "ENGINEERING_SMOKE_NOT_FULL_PILOT",
                                    "route": "direct", "real_model_training": True,
                                    "trainer": trainer}))
    # This only verifies an internally consistent format; it cannot attest a real optimizer ran.
    assert _prior_smoke_sha(manifest, frozen, "direct") == digest(manifest)
    trainer["reload_binding"]["prompt_token_ids_sha256"] = "b" * 64
    manifest.write_text(json.dumps({"preflight": prior, "preflight_sha256": _sha_report(prior),
                                    "execution_scope": "ENGINEERING_SMOKE_NOT_FULL_PILOT",
                                    "route": "direct", "real_model_training": True,
                                    "trainer": trainer}))
    with pytest.raises(ValueError, match="reload evidence"):
        _prior_smoke_sha(manifest, frozen, "direct")
