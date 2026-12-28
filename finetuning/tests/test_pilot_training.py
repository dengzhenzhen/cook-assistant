"""Self-authored T15 format checks; they do not represent model training."""

import hashlib
import json
import os
from pathlib import Path

import pytest

import recipe_distillation.pilot_training as pilot
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.pilot_training import (
    PilotConfig,
    _snapshot,
    _source_key,
    _validate_t01_targets,
    mask_assistant_answer,
    pad_masked_batch,
    preflight,
    trainer_configuration,
    validate_resume,
)
from recipe_distillation.split_pack import load_pinned_tokenizer


def test_real_pinned_template_masks_only_answer_and_eos():
    pytest.importorskip("transformers")
    root = Path(__file__).resolve().parents[1]
    tokenizer_dir = Path(os.environ.get("COOK_DISTILL_TOKENIZER_DIR",
                                        str(root / "models/qwen3-0.6b")))
    assert (tokenizer_dir / "tokenizer_config.json").is_file(), "fixed tokenizer path is absent"
    tokenizer, _ = load_pinned_tokenizer(tokenizer_dir, root / "environment.json")
    messages = [{"role": "system", "content": "非思考 JSON"},
                {"role": "user", "content": "番茄炒蛋原文"},
                {"role": "assistant", "content": '{"ok":true}'}]
    result = mask_assistant_answer(tokenizer, messages, 4096)
    boundary = result["prefix_tokens"]
    assert all(value == -100 for value in result["labels"][:boundary])
    assert result["labels"][boundary] != -100
    assert result["labels"][boundary + result["answer_tokens_with_eos"] - 1] == tokenizer.eos_token_id
    assert all(value == -100 for value in result["labels"][boundary +
                          result["answer_tokens_with_eos"]:])
    assert result["masked_template_tail_tokens"] >= 0
    batch = pad_masked_batch([result, {**result,
        "input_ids": result["input_ids"][:-1], "attention_mask": result["attention_mask"][:-1],
        "labels": result["labels"][:-1]}], tokenizer.pad_token_id)
    assert batch["labels"][0, :boundary].tolist() == [-100] * boundary
    assert batch["labels"][1, -1].item() == -100
    assert batch["attention_mask"][1, -1].item() == 0
    with pytest.raises(ValueError, match="never truncate"):
        mask_assistant_answer(tokenizer, messages, len(result["input_ids"]) - 1)


def test_pilot_config_and_missing_gold_fail_before_model_training(tmp_path):
    root = Path(__file__).resolve().parents[1]
    config = PilotConfig.model_validate_json((root / "configs/t15-pilot-v1.json").read_text())
    with pytest.raises(ValueError, match="invalid T15"):
        PilotConfig.model_validate({**config.model_dump(), "rank": 8})
    with pytest.raises(ValueError, match="invalid T15"):
        PilotConfig.model_validate({**config.model_dump(), "learning_rate": float("nan")})
    with pytest.raises(ValueError):
        PilotConfig.model_validate({**config.model_dump(), "max_spend_usd": True})
    for field in ("train_microbatch_size", "eval_microbatch_size",
                  "gradient_accumulation_steps"):
        for invalid in (0, -1, True, 1.5):
            with pytest.raises(ValueError):
                PilotConfig.model_validate({**config.model_dump(), field: invalid})
    with pytest.raises(ValueError, match="T10 frozen gold manifest is absent"):
        preflight({"direct": tmp_path, "layered": tmp_path}, tmp_path / "gold",
                  tmp_path / "baseline", root / "models/qwen3-0.6b",
                  root / "environment.json", tmp_path / "budget.json", config)
    assert not list(tmp_path.rglob("checkpoint*"))


def test_t01_target_gate_needs_complete_independently_declared_values():
    targets = {"target_cpu_model": "self-authored CPU", "target_cpu_isa": "x86_64",
               "target_os": "self-authored OS", "llama_cpp_revision": "fixture-revision",
               "quantization": "fixture-q4", "target_cpu_cores": 4,
               "target_physical_ram_bytes": 16_000_000_000,
               "target_available_ram_bytes": 8_000_000_000,
               "threads": 4, "concurrency": 1, "timeout_ms": 30000,
               "input_tokens": 1024, "output_tokens": 1024, "context_tokens": 4096,
               "peak_rss_bytes": 12_000_000_000, "cold_start_ms": 5000,
               "first_token_p95_latency_ms": 1000,
               "target_cpu_p50_latency_ms": 5000,
               "target_cpu_p95_latency_ms": 15000,
               "minimum_automatic_pass_rate": 0.8, "maximum_fallback_rate": 0.2}
    assert _validate_t01_targets(targets) == targets
    for name, value in (("target_cpu_p95_latency_ms", None),
                        ("minimum_automatic_pass_rate", None),
                        ("target_cpu_p95_latency_ms", float("nan")),
                        ("minimum_automatic_pass_rate", True),
                        ("target_cpu_cores", 0)):
        altered = {**targets, name: value}
        with pytest.raises(ValueError, match="T01 target"):
            _validate_t01_targets(altered)


def test_t11_serialized_source_key_normalizes_without_hash_type_error():
    row = json.loads(json.dumps({"source_key": ["reviewed-source", 2]}))
    assert _source_key(row["source_key"]) == ("reviewed-source", 2)
    with pytest.raises(ValueError, match="source_key"):
        _source_key(["reviewed-source", True])


def test_actual_jsonl_train_count_cannot_be_replaced_by_manifest_claim(tmp_path, monkeypatch):
    def write_snapshot(path, manifest, records):
        path.mkdir()
        manifest["files"] = {}
        for name, rows in records.items():
            data = "".join(json.dumps(row) + "\n" for row in rows).encode()
            (path / name).write_bytes(data)
            manifest["files"][name] = {"count": len(rows),
                                       "sha256": hashlib.sha256(data).hexdigest()}
        data = json.dumps(manifest).encode()
        (path / "manifest.json").write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    root = Path(__file__).resolve().parents[1]
    config = PilotConfig.model_validate_json((root / "configs/t15-pilot-v1.json").read_text())
    gold_sha = "g" * 64
    monkeypatch.setattr(pilot, "_gold_snapshot", lambda _: ([], [], {"version": "self-authored"},
                                                        gold_sha))
    baseline_sha = write_snapshot(tmp_path / "baseline", {
        "gold_manifest_sha256": gold_sha, "gold_version": "self-authored", "case_count": 300,
        "same_case_ids_and_decoding": True, "rules_provenance": rules_provenance(),
        "config": {"input_policy": "request_only_base"}},
        {name: ([{"rules_sha256": rules_provenance()["sha256"]}] if name != "paired.jsonl"
                else [{}]) for name in ("direct.jsonl", "layered.jsonl", "paired.jsonl")})
    provenance = {"fixture": "pinned tokenizer"}
    monkeypatch.setattr(pilot, "load_pinned_tokenizer", lambda *_: (None, provenance))
    packs = {}
    for route in ("direct", "layered"):
        row = {"source_key": ["self-authored-source", 1]}
        files = {f"{split}.jsonl": [row] for split in ("train", "validation", "test",
                                                    "challenge")}
        files["rag_exclusion.jsonl"] = []
        packs[route] = write_snapshot(tmp_path / route, {
            "training_eligible": True, "gold_manifest_sha256": gold_sha,
            "gold_training_overlap": 0, "coverage": {"train_validated_distinct_count": 2000},
            "tokenizer": provenance, "prompt_sha256": pilot.PROMPT_SHA256,
            "response_schema_sha256": pilot.SCHEMA_SHA256, "split_counts": {"train": 1}}, files)
        assert _snapshot(tmp_path / route)[1]["train.jsonl"][0]["source_key"] == [
            "self-authored-source", 1]
    (tmp_path / "budget.json").write_text(json.dumps({"status": "frozen_before_training",
        "pack_manifest_sha256": packs, "baseline_manifest_sha256": baseline_sha}))
    with pytest.raises(ValueError, match="2000 actual"):
        preflight({"direct": tmp_path / "direct", "layered": tmp_path / "layered"},
                  tmp_path / "gold", tmp_path / "baseline", tmp_path / "tokenizer",
                  root / "environment.json", tmp_path / "budget.json", config)


def test_accepted_trl_peft_configuration_is_bounded(tmp_path):
    pytest.importorskip("trl")
    root = Path(__file__).resolve().parents[1]
    config = PilotConfig.model_validate_json((root / "configs/t15-pilot-v1.json").read_text())
    trainer, adapter = trainer_configuration(config, tmp_path / "run")
    assert trainer.max_length == 4096 and trainer.eval_strategy == "steps"
    assert trainer.load_best_model_at_end and trainer.packing is False
    assert trainer.per_device_train_batch_size == 1
    assert trainer.per_device_eval_batch_size == 1
    assert trainer.gradient_accumulation_steps == 8
    assert trainer.logging_nan_inf_filter is False and trainer.logging_steps == 1
    assert config.train_microbatch_size * config.gradient_accumulation_steps == 8
    assert adapter.r == 16 and adapter.task_type == "CAUSAL_LM"
    tiny, _ = trainer_configuration(config, tmp_path / "smoke", smoke_steps=1)
    assert tiny.max_steps == 1 and tiny.eval_steps == tiny.save_steps == 1
    assert tiny.load_best_model_at_end is False
    for invalid in (0, 3, True):
        with pytest.raises(ValueError, match="tiny smoke"):
            trainer_configuration(config, tmp_path / "invalid", smoke_steps=invalid)


def test_resume_keeps_pinned_inputs_and_accumulated_budget(tmp_path):
    root = Path(__file__).resolve().parents[1]
    config = PilotConfig.model_validate_json((root / "configs/t15-pilot-v1.json").read_text())
    report = {"config": config.model_dump(), "pack_manifest_sha256": {"direct": "a", "layered": "b"}}
    binding = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
    checkpoint = tmp_path / "checkpoint-manifest.json"
    checkpoint.write_text(json.dumps({"preflight_sha256": binding,
                                      "elapsed_seconds": 12, "spent_usd": 0.25}))
    validate_resume(checkpoint, report, 13, 0.30)
    with pytest.raises(ValueError, match="reset"):
        validate_resume(checkpoint, report, 10, 0.30)
    with pytest.raises(ValueError, match="budget"):
        validate_resume(checkpoint, report, 13, float("nan"))
    with pytest.raises(ValueError, match="budget"):
        validate_resume(checkpoint, report, float("inf"), 0.30)
    with pytest.raises(ValueError, match="exhausted"):
        validate_resume(checkpoint, report, config.max_runtime_seconds, 0.30)
    with pytest.raises(ValueError, match="different"):
        validate_resume(checkpoint, {**report, "pack_manifest_sha256": {}}, 13, 0.30)
