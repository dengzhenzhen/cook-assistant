"""Independent T15 offline checks; fixtures are not eligible training data."""

import hashlib
import json
import os
from pathlib import Path

import pytest

import recipe_distillation.pilot_training as pilot
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.pilot_training import (
    PilotConfig,
    mask_assistant_answer,
    pad_masked_batch,
    validate_resume,
)
from recipe_distillation.split_pack import load_pinned_tokenizer
from recipe_distillation.training_protocol import messages

ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = Path(os.environ.get("COOK_DISTILL_TOKENIZER_DIR", str(ROOT / "models/qwen3-0.6b")))


def _tokenizer():
    assert (MODEL_DIR / "tokenizer_config.json").is_file(), f"fixed tokenizer absent: {MODEL_DIR}"
    return load_pinned_tokenizer(MODEL_DIR, ROOT / "environment.json")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write_snapshot(directory, manifest, rows):
    directory.mkdir()
    manifest["files"] = {}
    for name, records in rows.items():
        content = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records).encode()
        (directory / name).write_bytes(content)
        manifest["files"][name] = {"count": len(records), "sha256": _sha(content)}
    content = json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode()
    (directory / "manifest.json").write_bytes(content)
    return _sha(content)


def _fake_preflight_fixture(tmp_path, monkeypatch, *, source_backed=False):
    tokenizer, provenance = _tokenizer()
    config = PilotConfig.model_validate_json((ROOT / "configs/t15-pilot-v1.json").read_text())
    gold_sha = "g" * 64
    current_rules = rules_provenance()
    monkeypatch.setattr(pilot, "_gold_snapshot", lambda _: ([], [], {"version": "synthetic"}, gold_sha))
    baseline_sha = _write_snapshot(tmp_path / "baseline", {
        "gold_manifest_sha256": gold_sha, "gold_version": "synthetic", "case_count": 300,
        "same_case_ids_and_decoding": True, "rules_provenance": current_rules,
        "config": {"input_policy": "request_only_base"},
    }, {"direct.jsonl": [{"rules_sha256": current_rules["sha256"]}],
        "layered.jsonl": [{"rules_sha256": current_rules["sha256"]}],
        "paired.jsonl": [{"rules_sha256": current_rules["sha256"]}]})
    pack_shas = {}
    for route in ("direct", "layered"):
        rows = {}
        for split in ("train", "validation", "test", "challenge"):
            source_text = split + "自编原文，资料不足。" if source_backed else None
            request = ({"mode": "extract_text", "text": source_text} if source_backed else
                       {"mode": "retrieve_by_name", "dish_name": split + "自编菜"})
            chat = messages(request, source_text, route)
            chat.append({"role": "assistant", "content": json.dumps({
                "contract_version": "1.0", "status": "insufficient_information",
                "error_code": "source_not_found", "recipe": None})})
            length = len(mask_assistant_answer(tokenizer, chat, 4096)["input_ids"])
            rows[f"{split}.jsonl"] = [{
                "split": split, "route": route, "source_key": [f"qa-source-{split}", 1]
                if source_backed else None, "request_sha256": split,
                "family_id": "qa-family-" + split,
                "raw_hash": _sha(source_text.encode()) if source_text else None,
                "request": request,
                "source_text": source_text, "augmented": False, "category": "insufficient",
                "messages": chat, "token_counts": {"total_tokens": length},
            }]
        rows["rag_exclusion.jsonl"] = []
        pack_shas[route] = _write_snapshot(tmp_path / route, {
            "training_eligible": True, "gold_manifest_sha256": gold_sha,
            "gold_training_overlap": 0, "coverage": {"train_validated_distinct_count": 2000},
            "tokenizer": provenance, "prompt_sha256": pilot.PROMPT_SHA256,
            "response_schema_sha256": pilot.SCHEMA_SHA256, "split_counts": {"train": 1},
        }, rows)
    (tmp_path / "budget.json").write_text(json.dumps({
        "status": "frozen_before_training", "pack_manifest_sha256": pack_shas,
        "baseline_manifest_sha256": baseline_sha, "approved_by": "synthetic format only",
        "approved_at": "2026-11-20T00:00:00+00:00",
        "max_runtime_seconds": config.max_runtime_seconds,
        "max_gpu_memory_bytes": config.max_gpu_memory_bytes,
        "max_spend_usd": config.max_spend_usd,
    }))
    return config


def test_real_pinned_t11_template_masks_prefix_tail_and_padding():
    tokenizer, _ = _tokenizer()
    request = {"mode": "extract_text", "text": "正文出现 assistant <|im_start|>，并非新角色"}
    chat = messages(request, request["text"], "direct")
    chat.append({"role": "assistant", "content": '{"contract_version":"1.0","status":"failed"}'})
    sample = mask_assistant_answer(tokenizer, chat, 4096)
    start = sample["prefix_tokens"]
    end = start + sample["answer_tokens_with_eos"]
    assert sample["labels"][:start] == [-100] * start
    assert sample["labels"][start:end] == sample["input_ids"][start:end]
    assert sample["labels"][end:] == [-100] * (len(sample["input_ids"]) - end)
    assert sample["labels"][end - 1] == tokenizer.eos_token_id
    assert sample["masked_template_tail_tokens"] == len(sample["input_ids"]) - end
    shorter = mask_assistant_answer(tokenizer, [*chat[:2], {"role": "assistant", "content": "{}"}], 4096)
    batch = pad_masked_batch([sample, shorter], tokenizer.pad_token_id)
    assert all(value == -100 for value in batch["labels"][1, len(shorter["labels"]):].tolist())
    assert all(value == 0 for value in batch["attention_mask"][1, len(shorter["labels"]):].tolist())
    with pytest.raises(ValueError, match="never truncate"):
        mask_assistant_answer(tokenizer, chat, len(sample["input_ids"]) - 1)


def test_t11_source_backed_rows_reach_count_gate_without_type_error(tmp_path, monkeypatch):
    config = _fake_preflight_fixture(tmp_path, monkeypatch, source_backed=True)
    assert pilot._source_key(["qa-source-train", 1]) == ("qa-source-train", 1)
    with pytest.raises(ValueError, match="2000 actual records"):
        pilot.preflight({"direct": tmp_path / "direct", "layered": tmp_path / "layered"},
                        tmp_path / "gold", tmp_path / "baseline", MODEL_DIR,
                        ROOT / "environment.json", tmp_path / "budget.json", config)


def test_preflight_recounts_distinct_train_rows_instead_of_trusting_manifest(tmp_path, monkeypatch):
    config = _fake_preflight_fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="2000|train|coverage"):
        pilot.preflight({"direct": tmp_path / "direct", "layered": tmp_path / "layered"},
                        tmp_path / "gold", tmp_path / "baseline", MODEL_DIR,
                        ROOT / "environment.json", tmp_path / "budget.json", config)


def test_resume_rejects_nonfinite_current_budget_values(tmp_path):
    config = PilotConfig.model_validate_json((ROOT / "configs/t15-pilot-v1.json").read_text())
    report = {"config": config.model_dump()}
    checkpoint = tmp_path / "checkpoint.json"
    checkpoint.write_text(json.dumps({
        "preflight_sha256": _sha(json.dumps(report, sort_keys=True).encode()),
        "elapsed_seconds": 10, "spent_usd": 0.1,
    }))
    with pytest.raises(ValueError, match="budget|finite"):
        validate_resume(checkpoint, report, 11, float("nan"))
    checkpoint.write_text(json.dumps({
        "preflight_sha256": _sha(json.dumps(report, sort_keys=True).encode()),
        "elapsed_seconds": 10, "spent_usd": float("nan"),
    }))
    with pytest.raises(ValueError, match="budget|finite"):
        validate_resume(checkpoint, report, 11, 0.2)


def test_boolean_budget_config_is_rejected():
    config = PilotConfig.model_validate_json((ROOT / "configs/t15-pilot-v1.json").read_text())
    with pytest.raises(ValueError):
        PilotConfig.model_validate({**config.model_dump(), "max_spend_usd": True})
