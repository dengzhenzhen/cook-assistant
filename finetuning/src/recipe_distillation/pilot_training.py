"""T15 fail-closed pilot preparation; no optimizer is started by this module."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .cleaning import normalized_hash
from .metrics_provenance import rules_provenance
from .split_pack import CATEGORY_TARGETS, _gold_snapshot, load_pinned_tokenizer
from .training_protocol import PROMPT_SHA256, SCHEMA_SHA256, messages, validate_answer

PILOT_VERSION = "t15-pilot-1.0"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_key(value: object) -> tuple[str, int] | None:
    if value is None:
        return None
    if (not isinstance(value, list) or len(value) != 2 or
            not isinstance(value[0], str) or not value[0] or
            type(value[1]) is not int or value[1] < 1):
        raise ValueError("T11 source_key must be a serialized source ID/version pair")
    return value[0], value[1]


class PilotConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pilot_version: str = PILOT_VERSION
    seed: int = Field(strict=True, ge=0)
    rank: int = Field(strict=True)
    learning_rate: float = Field(strict=True)
    epochs: int = Field(strict=True, ge=1, le=3)
    max_context_tokens: int = Field(default=4096, strict=True, ge=4096)
    eval_steps: int = Field(default=50, strict=True, gt=0)
    early_stopping_patience: int = Field(default=2, strict=True, gt=0)
    train_microbatch_size: int = Field(default=1, strict=True, gt=0)
    eval_microbatch_size: int = Field(default=1, strict=True, gt=0)
    gradient_accumulation_steps: int = Field(default=8, strict=True, gt=0)
    max_runtime_seconds: int = Field(strict=True, gt=0)
    max_gpu_memory_bytes: int = Field(strict=True, gt=0)
    max_spend_usd: float = Field(strict=True, gt=0)

    @model_validator(mode="after")
    def checked(self):
        if (self.pilot_version != PILOT_VERSION or self.rank not in {16, 32} or
                not math.isfinite(self.learning_rate) or
                not 5e-5 <= self.learning_rate <= 2e-4 or
                not math.isfinite(self.max_spend_usd)):
            raise ValueError("invalid T15 pilot configuration")
        return self


def mask_assistant_answer(tokenizer, messages: list[dict], max_length: int) -> dict:
    """Compare actual pinned chat-template prefix and full tokens, then mask exactly."""
    if ([item.get("role") for item in messages] != ["system", "user", "assistant"] or
            not all(isinstance(item.get("content"), str) for item in messages)):
        raise ValueError("T15 requires system/user/assistant messages")
    prefix = tokenizer.apply_chat_template(messages[:-1], tokenize=True,
                                            add_generation_prompt=True, enable_thinking=False)
    full = tokenizer.apply_chat_template(messages, tokenize=True,
                                          add_generation_prompt=False, enable_thinking=False)
    answer = tokenizer(messages[-1]["content"], add_special_tokens=False)["input_ids"]
    eos = tokenizer.eos_token_id
    if (not answer or len(full) > max_length or full[:len(prefix)] != prefix or
            full[len(prefix):len(prefix) + len(answer)] != answer or
            full[len(prefix) + len(answer):len(prefix) + len(answer) + 1] != [eos] or
            eos in answer):
        raise ValueError("T15 template boundary, EOS or length mismatch; never truncate target")
    end = len(prefix) + len(answer) + 1
    labels = [-100] * len(prefix) + full[len(prefix):end] + [-100] * (len(full) - end)
    assert len(labels) == len(full) and labels[end - 1] == eos
    return {"input_ids": full, "attention_mask": [1] * len(full), "labels": labels,
            "prefix_tokens": len(prefix), "answer_tokens_with_eos": len(answer) + 1,
            "masked_template_tail_tokens": len(full) - end}


def pad_masked_batch(features: list[dict], pad_token_id: int) -> dict:
    """Collate pretokenized masks; user, system, template tail and padding never train."""
    if not features or type(pad_token_id) is not int:
        raise ValueError("invalid T15 masked batch")
    import torch

    length = max(len(item["input_ids"]) for item in features)
    result = {"input_ids": [], "attention_mask": [], "labels": []}
    for item in features:
        size = len(item["input_ids"])
        if (not size or len(item["labels"]) != size or
                len(item["attention_mask"]) != size or
                not any(label != -100 for label in item["labels"])):
            raise ValueError("invalid T15 masked sample")
        pad = length - size
        result["input_ids"].append(item["input_ids"] + [pad_token_id] * pad)
        result["attention_mask"].append(item["attention_mask"] + [0] * pad)
        result["labels"].append(item["labels"] + [-100] * pad)
    return {key: torch.tensor(value, dtype=torch.long) for key, value in result.items()}


def trainer_configuration(config: PilotConfig, output_dir: Path, *, fp16: bool = False,
                          smoke_steps: int | None = None,
                          target_modules: tuple[str, ...] | None = None):
    """Construct pinned TRL/PEFT objects; only prevalidated masked datasets may be supplied."""
    if smoke_steps is not None and (type(smoke_steps) is not int or not 1 <= smoke_steps <= 2):
        raise ValueError("T15 tiny smoke optimizer steps must be 1 or 2")
    from peft import LoraConfig
    from trl import SFTConfig

    trainer = SFTConfig(output_dir=str(output_dir), seed=config.seed, data_seed=config.seed,
                        learning_rate=config.learning_rate, num_train_epochs=config.epochs,
                        max_length=config.max_context_tokens, packing=False,
                        eval_strategy="steps", eval_steps=1 if smoke_steps else config.eval_steps,
                        save_strategy="steps", save_steps=1 if smoke_steps else config.eval_steps,
                        max_steps=smoke_steps if smoke_steps else -1,
                        load_best_model_at_end=smoke_steps is None,
                        metric_for_best_model="eval_loss",
                        greater_is_better=False, gradient_checkpointing=True,
                        per_device_train_batch_size=config.train_microbatch_size,
                        per_device_eval_batch_size=config.eval_microbatch_size,
                        gradient_accumulation_steps=config.gradient_accumulation_steps,
                        logging_strategy="steps", logging_steps=1,
                        logging_nan_inf_filter=False,
                        report_to="none", push_to_hub=False, bf16=False, fp16=fp16,
                        assistant_only_loss=False, completion_only_loss=False,
                        remove_unused_columns=False)
    modules = target_modules or ("q_proj", "k_proj", "v_proj", "o_proj",
                                 "gate_proj", "up_proj", "down_proj")
    if (not modules or len(set(modules)) != len(modules) or
            any(not isinstance(name, str) or not name.isidentifier() for name in modules)):
        raise ValueError("T15 LoRA target modules are invalid")
    adapter = LoraConfig(task_type="CAUSAL_LM", r=config.rank, lora_alpha=2 * config.rank,
                         lora_dropout=0.05, bias="none",
                         target_modules=list(modules))
    return trainer, adapter


def _snapshot(directory: Path) -> tuple[dict, dict[str, list[dict]], str]:
    manifest_bytes = (directory / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    rows = {}
    for name, info in manifest["files"].items():
        data = (directory / name).read_bytes()
        if _sha(data) != info["sha256"]:
            raise ValueError(f"T15 snapshot hash mismatch: {name}")
        rows[name] = [json.loads(line) for line in data.splitlines() if line]
        if len(rows[name]) != info["count"]:
            raise ValueError(f"T15 snapshot count mismatch: {name}")
    return manifest, rows, _sha(manifest_bytes)


def _validate_t01_targets(budget: dict) -> dict:
    """Bind all T01 hardware, latency and quality targets before first training."""
    strings = ("target_cpu_model", "target_cpu_isa", "target_os", "llama_cpp_revision",
               "quantization")
    positive_ints = ("target_cpu_cores", "target_physical_ram_bytes",
                     "target_available_ram_bytes", "threads", "concurrency",
                     "timeout_ms", "input_tokens", "output_tokens", "context_tokens",
                     "peak_rss_bytes")
    positive_numbers = ("cold_start_ms", "first_token_p95_latency_ms",
                        "target_cpu_p50_latency_ms", "target_cpu_p95_latency_ms")
    rates = ("minimum_automatic_pass_rate", "maximum_fallback_rate")
    targets = {name: budget.get(name) for name in (*strings, *positive_ints,
                                                   *positive_numbers, *rates)}
    if (any(not isinstance(targets[name], str) or not targets[name].strip()
            for name in strings) or
            any(type(targets[name]) is not int or targets[name] <= 0
                for name in positive_ints) or
            any(type(targets[name]) not in (int, float) or
                not math.isfinite(targets[name]) or targets[name] <= 0
                for name in positive_numbers) or
            any(type(targets[name]) not in (int, float) or
                not math.isfinite(targets[name]) or not 0 <= targets[name] <= 1
                for name in rates)):
        raise ValueError("T01 target hardware, performance and quality ceilings must be frozen")
    if (targets["target_available_ram_bytes"] > targets["target_physical_ram_bytes"] or
            targets["target_cpu_p50_latency_ms"] > targets["target_cpu_p95_latency_ms"] or
            targets["minimum_automatic_pass_rate"] <= 0):
        raise ValueError("T01 target hardware, performance and quality ceilings are inconsistent")
    return targets


def preflight(pack_dirs: dict[str, Path], gold_dir: Path, baseline_dir: Path,
              tokenizer_dir: Path, environment: Path, budget_file: Path,
              config: PilotConfig) -> dict:
    """Validate immutable inputs and route pairing before any model or optimizer load."""
    if set(pack_dirs) != {"direct", "layered"}:
        raise ValueError("T15 requires independently reviewed direct and layered packs")
    _, gold_exclusion, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
    baseline, baseline_rows, baseline_sha = _snapshot(baseline_dir)
    current_rules = rules_provenance()
    if (baseline.get("gold_manifest_sha256") != gold_sha or
            baseline.get("gold_version") != gold_manifest["version"] or
            baseline.get("case_count", 0) < 300 or
            baseline.get("same_case_ids_and_decoding") is not True or
            baseline.get("rules_provenance") != current_rules or
            baseline.get("config", {}).get("input_policy") != "request_only_base" or
            not {"direct.jsonl", "layered.jsonl", "paired.jsonl"} <= set(baseline["files"]) or
            any(row.get("rules_sha256") != current_rules["sha256"]
                for route in ("direct", "layered")
                for row in baseline_rows.get(f"{route}.jsonl", []))):
        raise ValueError("T12 frozen request-only A/B baseline is absent or incompatible")
    tokenizer, provenance = load_pinned_tokenizer(tokenizer_dir, environment)
    blocked_sources = {(item["source_id"], item["source_version"]) for item in gold_exclusion
                       if item["source_id"]}
    blocked_families = {item["family_id"] for item in gold_exclusion if item["family_id"]}
    blocked_hashes = {item["raw_hash"] for item in gold_exclusion if item["raw_hash"]}
    blocked_requests = {item["request_sha256"] for item in gold_exclusion
                        if item["source_id"] is None}
    packs = {}
    paired = {}
    for route, directory in pack_dirs.items():
        manifest, rows, manifest_sha = _snapshot(directory)
        if (manifest.get("training_eligible") is not True or
                manifest.get("gold_manifest_sha256") != gold_sha or
                manifest.get("gold_training_overlap") != 0 or
                manifest.get("coverage", {}).get("train_validated_distinct_count", 0) < 2000 or
                manifest.get("tokenizer") != provenance or
                manifest.get("prompt_sha256") != PROMPT_SHA256 or
                manifest.get("response_schema_sha256") != SCHEMA_SHA256 or
                manifest.get("split_counts", {}).get("train") != len(rows.get("train.jsonl", [])) or
                rows.get("rag_exclusion.jsonl") is None):
            raise ValueError(f"T11 {route} pack is not training eligible")
        if rows["rag_exclusion.jsonl"] != gold_exclusion:
            raise ValueError("T11 Gold exclusion snapshot mismatch")
        if len(rows.get("train.jsonl", [])) < 2000:
            raise ValueError("T15 train needs 2000 actual records")
        identities = set()
        train_unique = {}
        sample_ids = set()
        for split in ("train", "validation", "test", "challenge"):
            if not rows.get(f"{split}.jsonl"):
                raise ValueError(f"T11 {route} split {split} is empty")
            for item in rows[f"{split}.jsonl"]:
                if item.get("split") != split or item.get("route") != route:
                    raise ValueError("T11 route or split row mismatch")
                if (item.get("prompt_sha256") != PROMPT_SHA256 or
                        item.get("response_schema_sha256") != SCHEMA_SHA256 or
                        item["messages"][:2] != messages(item["request"], item["source_text"], route)):
                    raise ValueError("T11 training message or instruction hash mismatch")
                answer = json.loads(item["messages"][2]["content"])
                if validate_answer(item["source_text"], route, answer) != item["response_kind"]:
                    raise ValueError("T11 training answer kind mismatch")
                expected_id = _sha(json.dumps({"request": item["request_sha256"],
                    "answer": answer, "variant": item["source_text"]},
                    ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
                if item.get("sample_id") != expected_id or expected_id in sample_ids:
                    raise ValueError("T11 sample ID is stale or duplicated")
                sample_ids.add(expected_id)
                source_key = _source_key(item["source_key"])
                if (source_key in blocked_sources or
                        item["family_id"] in blocked_families or
                        item["raw_hash"] in blocked_hashes or
                        (source_key is None and
                         item["request_sha256"] in blocked_requests)):
                    raise ValueError("T11 Gold identity leaked into T15 pilot")
                key = (split, source_key or item["request_sha256"],
                       _sha(json.dumps(item["request"], sort_keys=True).encode()),
                       item["source_text"], item["augmented"], item["category"])
                if key in identities:
                    raise ValueError("T11 duplicate pilot input identity")
                identities.add(key)
                mask = mask_assistant_answer(tokenizer, item["messages"],
                                             config.max_context_tokens)
                if mask["answer_tokens_with_eos"] < 2:
                    raise ValueError("T15 assistant answer is empty")
                if item["token_counts"]["total_tokens"] > config.max_context_tokens:
                    raise ValueError("T11 sample exceeds T15 context")
                if split == "train":
                    text = item["source_text"] or item["request"].get("dish_name", "")
                    distinct_key = item.get("source_free_name_key") or normalized_hash(text)
                    previous = train_unique.get(distinct_key)
                    if previous is not None and (previous["messages"][2]["content"] !=
                                                 item["messages"][2]["content"] or
                                                 previous["category"] != item["category"]):
                        raise ValueError("T15 duplicate train input has conflicting labels")
                    train_unique.setdefault(distinct_key, item)
        actual_count = len(train_unique)
        if (actual_count < 2000 or
                manifest["coverage"]["train_validated_distinct_count"] != actual_count):
            raise ValueError("T15 train needs 2000 actual distinct validated records")
        category_counts = {name: sum(item["category"] == name for item in train_unique.values())
                           for name in CATEGORY_TARGETS}
        tolerance = manifest["config"]["category_tolerance"]
        if (type(tolerance) not in (int, float) or not math.isfinite(tolerance) or
                not 0 <= tolerance <= 0.05 or
                any(abs(category_counts[name] / actual_count - target) > tolerance
                    for name, target in CATEGORY_TARGETS.items()) or
                manifest["coverage"]["train_category_counts"] != {
                    name: count for name, count in category_counts.items() if count}):
            raise ValueError("T15 train categories differ from validated T11 coverage")
        paired[route] = identities
        packs[route] = manifest_sha
    if paired["direct"] != paired["layered"]:
        raise ValueError("T15 A/B packs differ in original input, augmentation or split")
    budget = json.loads(budget_file.read_text(encoding="utf-8"))
    try:
        approved_at = datetime.fromisoformat(budget["approved_at"].replace("Z", "+00:00"))
    except (KeyError, AttributeError, ValueError, TypeError):
        approved_at = None
    if (budget.get("status") != "frozen_before_training" or
            budget.get("pack_manifest_sha256") != packs or
            budget.get("baseline_manifest_sha256") != baseline_sha or
            not isinstance(budget.get("approved_by"), str) or not budget["approved_by"].strip() or
            approved_at is None or approved_at.tzinfo is None or
            type(budget.get("max_runtime_seconds")) is not int or
            type(budget.get("max_gpu_memory_bytes")) is not int or
            type(budget.get("max_spend_usd")) not in (int, float) or
            type(budget.get("hourly_rate_usd")) not in (int, float) or
            not math.isfinite(budget["hourly_rate_usd"]) or budget["hourly_rate_usd"] <= 0 or
            budget.get("max_runtime_seconds") != config.max_runtime_seconds or
            budget.get("max_gpu_memory_bytes") != config.max_gpu_memory_bytes or
            budget.get("max_spend_usd") != config.max_spend_usd):
        raise ValueError("T15 training budget is not frozen for these exact inputs")
    t01_targets = _validate_t01_targets(budget)
    student = json.loads(environment.read_text(encoding="utf-8"))["student"]
    if (_file_sha(tokenizer_dir / "config.json") != student["config_sha256"] or
            _file_sha(tokenizer_dir / "model.safetensors") != student["model_safetensors_sha256"]):
        raise ValueError("T02 student model files changed from pinned revision")
    return {"pilot_version": PILOT_VERSION, "pack_manifest_sha256": packs,
            "gold_manifest_sha256": gold_sha, "baseline_manifest_sha256": baseline_sha,
            "tokenizer": provenance, "model": {"repo": student["repo"],
                "revision": student["revision"], "config_sha256": student["config_sha256"],
                "model_safetensors_sha256": student["model_safetensors_sha256"]},
            "prompt_sha256": PROMPT_SHA256, "response_schema_sha256": SCHEMA_SHA256,
            "rules_sha256": current_rules["sha256"],
            "config": config.model_dump(),
            "effective_train_batch_per_device": (config.train_microbatch_size *
                                                  config.gradient_accumulation_steps),
            "hourly_rate_usd": budget["hourly_rate_usd"],
            "t01_targets": t01_targets,
            "paired_input_count": len(paired["direct"]), "budget_sha256": _sha(budget_file.read_bytes()),
            "readiness": "PRECHECK_ONLY_NO_TRAINING"}


def validate_resume(checkpoint_manifest: Path, preflight_report: dict,
                    elapsed_seconds: float, spent_usd: float) -> None:
    """Do not resume a checkpoint with different data/config or reset spent budget."""
    saved = json.loads(checkpoint_manifest.read_text(encoding="utf-8"))
    if saved.get("preflight_sha256") != _sha(json.dumps(preflight_report, sort_keys=True).encode()):
        raise ValueError("T15 checkpoint is for different pinned inputs")
    for name, value in (("elapsed_seconds", elapsed_seconds), ("spent_usd", spent_usd)):
        old = saved.get(name)
        if (type(old) not in (int, float) or type(value) not in (int, float) or
                not math.isfinite(old) or not math.isfinite(value) or
                old < 0 or value < 0 or value < old):
            raise ValueError("T15 resume cannot reset accumulated budget")
    config = preflight_report["config"]
    if elapsed_seconds >= config["max_runtime_seconds"] or spent_usd >= config["max_spend_usd"]:
        raise ValueError("T15 resume budget exhausted")
