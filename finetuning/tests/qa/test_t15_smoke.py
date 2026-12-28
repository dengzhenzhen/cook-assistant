"""Independent T15 tiny-smoke gates with synthetic records and Toy engines only."""

import hashlib
import json
from pathlib import Path

import pytest

from recipe_distillation.pilot_runner import (
    CHECKPOINT_FILES,
    BudgetMonitor,
    TinySmokeConfig,
    _prior_smoke_sha,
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


def _fixture(tmp_path):
    config = PilotConfig.model_validate_json((ROOT / "configs/t15-pilot-v1.json").read_text())
    smoke = TinySmokeConfig.model_validate_json((ROOT / "configs/t15-tiny-smoke-v1.json").read_text())
    pack = tmp_path / "direct"
    pack.mkdir()
    files = {}
    for split, count in (("train", 10), ("validation", 5)):
        rows = [{"sample_id": f"{split}-{index:02d}", "messages": [
            {"role": "system", "content": "system"},
            {"role": "user", "content": f"自编{index}"},
            {"role": "assistant", "content": "{}"},
        ]} for index in range(count)]
        data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
        (pack / f"{split}.jsonl").write_bytes(data)
        files[f"{split}.jsonl"] = {"count": count, "sha256": hashlib.sha256(data).hexdigest()}
    manifest = json.dumps({"files": files}).encode()
    (pack / "manifest.json").write_bytes(manifest)
    report = {"pilot_version": config.pilot_version, "config": config.model_dump(),
              "model": {"revision": "self-authored-revision"},
              "hourly_rate_usd": 1.0, "tokenizer": {"toy": True},
              "pack_manifest_sha256": {"direct": hashlib.sha256(manifest).hexdigest()},
              "readiness": "PRECHECK_ONLY_NO_TRAINING"}
    observed = []

    class ToyEngine:
        def __init__(self, *_args):
            observed.append("constructed")

        def train(self, train, validation, _monitor, checked, resume_dir):
            observed.append((len(train), len(validation), checked["smoke"]["max_steps"],
                             resume_dir is not None))
            return {"toy_only": True}

    kwargs = {"pack_dirs": {"direct": pack, "layered": tmp_path / "layered"},
              "gold_dir": tmp_path / "gold", "baseline_dir": tmp_path / "baseline",
              "tokenizer_dir": tmp_path / "tokenizer", "environment": tmp_path / "environment",
              "budget_file": tmp_path / "budget", "config": config, "route": "direct",
              "output_root": tmp_path / "runs", "version": "smoke", "smoke": smoke,
              "preflight_fn": lambda *_: report,
              "tokenizer_loader": lambda *_: (TinyTokenizer(), {"toy": True}),
              "engine_factory": ToyEngine, "clock": lambda: 0.0}
    return kwargs, report, observed


def test_smoke_config_bounds_and_real_trl_step_configuration(tmp_path):
    kwargs, _report, _observed = _fixture(tmp_path)
    smoke = kwargs["smoke"]
    assert (smoke.train_samples, smoke.validation_samples, smoke.max_steps) == (8, 4, 1)
    for field, bad in (("train_samples", 17), ("validation_samples", 9),
                       ("max_steps", 3), ("max_steps", True)):
        with pytest.raises(ValueError):
            TinySmokeConfig.model_validate({**smoke.model_dump(), field: bad})
    args, _adapter = trainer_configuration(kwargs["config"], tmp_path / "trl", smoke_steps=1)
    assert args.max_steps == args.eval_steps == args.save_steps == 1
    assert args.load_best_model_at_end is False
    assert args.per_device_train_batch_size == 1
    assert args.gradient_accumulation_steps == 8


def test_full_preflight_failure_blocks_smoke_before_subset_engine_and_directory(tmp_path):
    kwargs, _report, observed = _fixture(tmp_path)

    def blocked(*_args):
        raise ValueError("synthetic Gold/budget gate failed")

    with pytest.raises(ValueError, match="Gold/budget gate"):
        run_pilot(**{**kwargs, "preflight_fn": blocked})
    assert observed == [] and not kwargs["output_root"].exists()


def test_smoke_subset_artifact_and_resume_bind_steps_and_sample_ids(tmp_path):
    kwargs, _report, observed = _fixture(tmp_path)
    result = run_pilot(**kwargs)
    assert observed == ["constructed", (8, 4, 1, False)]
    assert result["execution_scope"] == "ENGINEERING_SMOKE_NOT_FULL_PILOT"
    assert result["real_model_training"] is False
    assert result["preflight"]["smoke_subset"] == {
        "train": [f"train-{index:02d}" for index in range(8)],
        "validation": [f"validation-{index:02d}" for index in range(4)]}
    assert (tmp_path / "runs/smoke/pilot-smoke-manifest.json").is_file()
    assert not (tmp_path / "runs/smoke/pilot-run-manifest.json").exists()

    checkpoint = tmp_path / "runs/resume/checkpoint-1"
    checkpoint.mkdir(parents=True)
    for name in CHECKPOINT_FILES:
        (checkpoint / name).write_bytes(name.encode())
    monitor = BudgetMonitor(result["preflight"], elapsed_seconds=10, spent_usd=0.01,
                            clock=lambda: 0.0)
    write_checkpoint_manifest(checkpoint, result["preflight"], monitor, 1)
    resumed = run_pilot(**{**kwargs, "version": "resume", "resume_dir": checkpoint})
    assert resumed["execution_scope"] == "ENGINEERING_SMOKE_NOT_FULL_PILOT"
    assert observed[-1] == (8, 4, 1, True)

    stale = tmp_path / "runs/stale/checkpoint-1"
    stale.mkdir(parents=True)
    for name in CHECKPOINT_FILES:
        (stale / name).write_bytes(name.encode())
    write_checkpoint_manifest(stale, result["preflight"], monitor, 1)
    changed = TinySmokeConfig.model_validate({**kwargs["smoke"].model_dump(), "max_steps": 2})
    with pytest.raises(ValueError, match="preflight|different|binding"):
        run_pilot(**{**kwargs, "version": "stale", "resume_dir": stale, "smoke": changed})


def test_full_real_pilot_rejects_toy_smoke_and_missing_proof_before_loader(tmp_path):
    kwargs, report, _observed = _fixture(tmp_path)
    result = run_pilot(**kwargs)
    smoke_manifest = tmp_path / "runs/smoke/pilot-smoke-manifest.json"
    assert result["real_model_training"] is False
    with pytest.raises(ValueError, match="Toy-only"):
        _prior_smoke_sha(smoke_manifest, report, "direct")

    def forbidden_loader(*_args):
        raise AssertionError("model/tokenizer loading must not start")

    for prior in (None, smoke_manifest):
        with pytest.raises(ValueError, match="tiny-smoke|Toy-only"):
            run_pilot(**{**kwargs, "version": "full", "smoke": None,
                         "engine_factory": None, "prior_smoke_manifest": prior,
                         "tokenizer_loader": forbidden_loader})
    assert not (tmp_path / "runs/full").exists()


def _synthetic_relabelled_toy_proof(tmp_path):
    torch = pytest.importorskip("torch")
    safetensors = pytest.importorskip("safetensors.torch")
    kwargs, report, _observed = _fixture(tmp_path)
    run_pilot(**kwargs)
    proof_dir = tmp_path / "proof"
    (proof_dir / "adapter").mkdir(parents=True)
    adapter = proof_dir / "adapter/adapter_model.safetensors"
    curve = proof_dir / "training-curve.json"
    safetensors.save_file({
        "base_model.model.layers.0.self_attn.q_proj.lora_A.default.weight": torch.ones((1, 1)),
        "base_model.model.layers.0.self_attn.q_proj.lora_B.default.weight": torch.ones((1, 1)),
    }, adapter)
    adapter_config = proof_dir / "adapter/adapter_config.json"
    adapter_config.write_text(json.dumps({"peft_type": "LORA", "task_type": "CAUSAL_LM",
                                          "r": kwargs["config"].rank,
                                          "base_model_name_or_path": "self-authored base"}))
    curve.write_text(json.dumps({"format": "t15-training-curve-1", "history": [
        {"step": 1, "loss": 0.5}, {"step": 1, "eval_loss": 0.4}]}))
    manifest = json.loads((tmp_path / "runs/smoke/pilot-smoke-manifest.json").read_text())
    manifest["real_model_training"] = True  # Explicitly synthetic gate-consumption fixture.
    adapter_sha = hashlib.sha256(adapter.read_bytes()).hexdigest()
    manifest["trainer"] = {"reload_generated_tokens": [1],
                           "reload_smoke_only_not_quality": True,
                           "adapter_model_sha256": adapter_sha,
                           "adapter_config_sha256": hashlib.sha256(
                               adapter_config.read_bytes()).hexdigest(),
                           "training_curve_sha256": hashlib.sha256(curve.read_bytes()).hexdigest(),
                           "reload_binding": {"adapter_model_sha256": adapter_sha,
                                              "model_revision": report["model"]["revision"],
                                              "tokenizer_sha256": _sha_report(report["tokenizer"]),
                                              "prompt_token_ids_sha256": manifest["preflight"][
                                                  "smoke_reload_prompt_sha256"],
                                              "validation_sample_id": manifest["preflight"][
                                                  "smoke_subset"]["validation"][0]}}
    proof = proof_dir / "pilot-smoke-manifest.json"
    proof.write_text(json.dumps(manifest))
    return kwargs, report, proof, manifest, curve, adapter


def test_prior_smoke_requires_route_inputs_adapter_curve_and_reload_proof(tmp_path):
    _kwargs, report, proof, manifest, curve, _adapter = _synthetic_relabelled_toy_proof(tmp_path)
    assert _prior_smoke_sha(proof, report, "direct") == hashlib.sha256(proof.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="different inputs"):
        _prior_smoke_sha(proof, report, "layered")
    with pytest.raises(ValueError, match="different inputs"):
        _prior_smoke_sha(proof, {**report, "hourly_rate_usd": 2.0}, "direct")
    for changed in ({"adapter_model_sha256": None}, {"training_curve_sha256": None},
                    {"reload_generated_tokens": []}):
        proof.write_text(json.dumps({**manifest, "trainer": {**manifest["trainer"], **changed}}))
        with pytest.raises(ValueError, match="different inputs"):
            _prior_smoke_sha(proof, report, "direct")
    proof.write_text(json.dumps(manifest))
    curve.unlink()
    with pytest.raises(ValueError, match="different inputs"):
        _prior_smoke_sha(proof, report, "direct")


@pytest.mark.parametrize("invalid", ["nonsafetensors", "empty_curve", "unbound_reload"])
def test_malformed_relabelled_toy_proof_cannot_unlock_model_loader(tmp_path, invalid):
    kwargs, _report, proof, manifest, curve, adapter = _synthetic_relabelled_toy_proof(tmp_path)
    if invalid == "nonsafetensors":
        adapter.write_bytes(b"not a safetensors adapter")
        manifest["trainer"]["adapter_model_sha256"] = hashlib.sha256(
            adapter.read_bytes()).hexdigest()
    elif invalid == "empty_curve":
        curve.write_text(json.dumps({"format": "t15-training-curve-1", "history": []}))
        manifest["trainer"]["training_curve_sha256"] = hashlib.sha256(
            curve.read_bytes()).hexdigest()
    else:
        manifest["trainer"].pop("reload_smoke_only_not_quality")
        manifest["trainer"]["reload_generated_tokens"] = ["self-reported-token"]
    proof.write_text(json.dumps(manifest))
    reached_loader = []

    def forbidden_loader(*_args):
        reached_loader.append(True)
        raise AssertionError("real model loader reached with forged Toy proof")

    with pytest.raises(ValueError, match="adapter|curve|smoke|proof"):
        run_pilot(**{**kwargs, "version": "full", "smoke": None,
                     "engine_factory": None, "prior_smoke_manifest": proof,
                     "tokenizer_loader": forbidden_loader})
    assert reached_loader == []


@pytest.mark.parametrize("invalid", ["adapter_rank", "missing_eval_loss",
                                    "prompt_binding", "validation_sample_binding"])
def test_prior_smoke_rejects_changed_structural_and_reload_bindings(tmp_path, invalid):
    _kwargs, report, proof, manifest, curve, _adapter = _synthetic_relabelled_toy_proof(tmp_path)
    if invalid == "adapter_rank":
        config_path = proof.parent / "adapter/adapter_config.json"
        config = json.loads(config_path.read_text())
        config["r"] = report["config"]["rank"] + 1
        config_path.write_text(json.dumps(config))
        manifest["trainer"]["adapter_config_sha256"] = hashlib.sha256(
            config_path.read_bytes()).hexdigest()
    elif invalid == "missing_eval_loss":
        curve.write_text(json.dumps({"format": "t15-training-curve-1", "history": [
            {"step": 1, "loss": 0.5}]}))
        manifest["trainer"]["training_curve_sha256"] = hashlib.sha256(
            curve.read_bytes()).hexdigest()
    elif invalid == "prompt_binding":
        manifest["trainer"]["reload_binding"]["prompt_token_ids_sha256"] = "0" * 64
    else:
        manifest["trainer"]["reload_binding"]["validation_sample_id"] = "wrong-sample"
    proof.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="LoRA|adapter|curve|reload"):
        _prior_smoke_sha(proof, report, "direct")
