"""Two-thousand-row T15 wiring fixture; external Gold/review/budget facts are simulated."""

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

import recipe_distillation.pilot_training as pilot
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.pilot_training import PilotConfig, mask_assistant_answer, preflight
from recipe_distillation.split_pack import CATEGORY_TARGETS, load_pinned_tokenizer
from recipe_distillation.training_protocol import messages

ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = Path(os.environ.get("COOK_DISTILL_TOKENIZER_DIR", str(ROOT / "models/qwen3-0.6b")))
COUNTS = {"normal": 1000, "noisy": 400, "complex": 300,
          "missing": 200, "retrieval_negative": 100}
T01_TARGETS = {
    "target_cpu_model": "synthetic-cpu", "target_cpu_isa": "synthetic-isa",
    "target_os": "synthetic-os", "llama_cpp_revision": "synthetic-revision",
    "quantization": "synthetic-q4", "target_cpu_cores": 8,
    "target_physical_ram_bytes": 32_000_000_000,
    "target_available_ram_bytes": 16_000_000_000,
    "threads": 4, "concurrency": 1, "timeout_ms": 30000,
    "input_tokens": 2048, "output_tokens": 512, "context_tokens": 4096,
    "peak_rss_bytes": 8_000_000_000, "cold_start_ms": 5000,
    "first_token_p95_latency_ms": 1000, "target_cpu_p50_latency_ms": 3000,
    "target_cpu_p95_latency_ms": 5000, "minimum_automatic_pass_rate": 0.8,
    "maximum_fallback_rate": 0.2,
}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _write_snapshot(directory, manifest, files):
    directory.mkdir(parents=True)
    manifest["files"] = {}
    for name, rows in files.items():
        data = "".join(_json(row) + "\n" for row in rows).encode()
        (directory / name).write_bytes(data)
        manifest["files"][name] = {"count": len(rows), "sha256": _sha(data)}
    data = (_json(manifest) + "\n").encode()
    (directory / "manifest.json").write_bytes(data)
    return _sha(data)


def _row(index, category, route, split, tokenizer):
    source = None if category == "retrieval_negative" else f"自编菜{index}原文，缺少时长。"
    request = ({"mode": "retrieve_by_name", "dish_name": f"自编菜{index}"}
               if source is None else {"mode": "extract_text", "text": source})
    answer = {"contract_version": "1.0", "status": "insufficient_information",
              "error_code": "source_not_found" if source is None else "incomplete_source",
              "recipe": None, "message": "自编不完整来源"}
    chat = [*messages(request, source, route), {"role": "assistant", "content": _json(answer)}]
    request_sha = _sha(_json(request).encode())
    token_count = len(mask_assistant_answer(tokenizer, chat, 4096)["input_ids"])
    return {"sample_id": _sha(_json({"request": request_sha, "answer": answer,
                                     "variant": source}).encode()),
            "request_sha256": request_sha,
            "source_key": None if source is None else [f"source-{index}", 1],
            "family_id": f"family-{index}", "raw_hash": _sha(source.encode()) if source else None,
            "source_text": source, "source_free_name_key": f"自编菜{index}" if source is None else None,
            "request": request, "split": split, "category": category,
            "augmented": False, "route": route, "response_kind": "non_success",
            "prompt_sha256": pilot.PROMPT_SHA256,
            "response_schema_sha256": pilot.SCHEMA_SHA256,
            "messages": chat, "token_counts": {"total_tokens": token_count},
            "challenge_tags": ["unseen_name", "unseen_source"] if split == "challenge" else []}


@pytest.fixture(scope="module")
def complete_synthetic_pack(tmp_path_factory):
    """Actual 2k rows per route; only external review/Gold/budget authority is simulated."""
    assert (MODEL_DIR / "tokenizer_config.json").is_file()
    tokenizer, provenance = load_pinned_tokenizer(MODEL_DIR, ROOT / "environment.json")
    root = tmp_path_factory.mktemp("t15-2k")
    config = PilotConfig.model_validate_json((ROOT / "configs/t15-pilot-v1.json").read_text())
    gold_sha = "g" * 64
    current_rules = rules_provenance()
    baseline_rows = [{"case_id": f"synthetic-{index}",
                      "rules_sha256": current_rules["sha256"]} for index in range(300)]
    baseline_sha = _write_snapshot(root / "baseline", {
        "gold_manifest_sha256": gold_sha, "gold_version": "self-authored",
        "case_count": 300, "same_case_ids_and_decoding": True,
        "rules_provenance": current_rules,
        "config": {"input_policy": "request_only_base"},
    }, {name: baseline_rows for name in ("direct.jsonl", "layered.jsonl", "paired.jsonl")})
    pack_hashes = {}
    for route in ("direct", "layered"):
        files = {f"{split}.jsonl": [] for split in ("train", "validation", "test", "challenge")}
        index = 0
        for category, count in COUNTS.items():
            for _ in range(count):
                files["train.jsonl"].append(_row(index, category, route, "train", tokenizer))
                index += 1
        for split in ("validation", "test", "challenge"):
            files[f"{split}.jsonl"].append(_row(index, "retrieval_negative", route,
                                                 split, tokenizer))
            index += 1
        files["rag_exclusion.jsonl"] = []
        pack_hashes[route] = _write_snapshot(root / route, {
            "training_eligible": True, "gold_manifest_sha256": gold_sha,
            "gold_training_overlap": 0,
            "coverage": {"train_validated_distinct_count": 2000,
                         "train_category_counts": COUNTS},
            "config": {"category_tolerance": 0.05},
            "tokenizer": provenance, "prompt_sha256": pilot.PROMPT_SHA256,
            "response_schema_sha256": pilot.SCHEMA_SHA256,
            "split_counts": {"train": 2000, "validation": 1, "test": 1, "challenge": 1},
        }, files)
    (root / "budget.json").write_text(_json({
        "status": "frozen_before_training", "pack_manifest_sha256": pack_hashes,
        "baseline_manifest_sha256": baseline_sha, "approved_by": "synthetic-format-only",
        "approved_at": "2026-11-20T00:00:00+00:00",
        "max_runtime_seconds": config.max_runtime_seconds,
        "max_gpu_memory_bytes": config.max_gpu_memory_bytes,
        "max_spend_usd": config.max_spend_usd,
        "hourly_rate_usd": 1.0,
        **T01_TARGETS,
    }))
    return root, config


def _preflight(root, config, monkeypatch):
    monkeypatch.setattr(pilot, "_gold_snapshot", lambda _: (
        [], [], {"version": "self-authored"}, "g" * 64))
    return preflight({"direct": root / "direct", "layered": root / "layered"},
                     root / "gold", root / "baseline", MODEL_DIR,
                     ROOT / "environment.json", root / "budget.json", config)


def _clone(root, target):
    shutil.copytree(root, target)
    return target


def test_2k_synthetic_wiring_reaches_precheck_only_ready(monkeypatch, complete_synthetic_pack):
    source, config = complete_synthetic_pack
    assert sum(COUNTS.values()) == 2000
    assert CATEGORY_TARGETS == {name: count / 2000 for name, count in COUNTS.items()}
    ready = _preflight(source, config, monkeypatch)
    assert ready["readiness"] == "PRECHECK_ONLY_NO_TRAINING"
    assert ready["paired_input_count"] == 2003
    assert ready["pack_manifest_sha256"]["direct"] != ready["pack_manifest_sha256"]["layered"]
    assert ready["t01_targets"] == T01_TARGETS


def test_missing_t01_performance_and_quality_targets_cannot_start_pilot(
    tmp_path, monkeypatch, complete_synthetic_pack,
):
    source, config = complete_synthetic_pack
    invalid = _clone(source, tmp_path / "missing-targets")
    budget = json.loads((invalid / "budget.json").read_text())
    budget.pop("target_cpu_p95_latency_ms")
    budget.pop("minimum_automatic_pass_rate")
    (invalid / "budget.json").write_text(_json(budget))
    assert "target_cpu_p95_latency_ms" not in budget
    assert "minimum_automatic_pass_rate" not in budget
    with pytest.raises(ValueError, match="T01|target|performance"):
        _preflight(invalid, config, monkeypatch)


@pytest.mark.parametrize("field,value", [
    ("target_cpu_cores", True),
    ("target_cpu_p95_latency_ms", float("nan")),
    ("target_available_ram_bytes", 64_000_000_000),
    ("minimum_automatic_pass_rate", 0),
    ("target_cpu_p50_latency_ms", 6000),
])
def test_t01_targets_reject_invalid_types_nonfinite_and_inconsistent_limits(field, value):
    invalid = {**T01_TARGETS, field: value}
    with pytest.raises(ValueError, match="T01 target"):
        pilot._validate_t01_targets(invalid)


def test_2k_synthetic_wiring_rejects_hash_count_length_budget_and_unpaired_inputs(
    tmp_path, monkeypatch, complete_synthetic_pack,
):
    source, config = complete_synthetic_pack

    hashed = _clone(source, tmp_path / "hashed")
    with (hashed / "direct/train.jsonl").open("ab") as stream:
        stream.write(b" ")
    with pytest.raises(ValueError, match="snapshot hash mismatch"):
        _preflight(hashed, config, monkeypatch)

    short = _clone(source, tmp_path / "short")
    path = short / "direct/train.jsonl"
    rows = [_ for _ in path.read_text().splitlines() if _][:-1]
    path.write_text("\n".join(rows) + "\n")
    manifest_path = short / "direct/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["train.jsonl"] = {"count": 1999, "sha256": _sha(path.read_bytes())}
    manifest["split_counts"]["train"] = 1999
    manifest_path.write_text(_json(manifest) + "\n")
    with pytest.raises(ValueError, match="2000 actual records"):
        _preflight(short, config, monkeypatch)

    overlong = _clone(source, tmp_path / "overlong")
    path = overlong / "direct/train.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows[0]["token_counts"]["total_tokens"] = 4097
    path.write_text("".join(_json(row) + "\n" for row in rows))
    manifest_path = overlong / "direct/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["train.jsonl"]["sha256"] = _sha(path.read_bytes())
    manifest_path.write_text(_json(manifest) + "\n")
    with pytest.raises(ValueError, match="exceeds T15 context"):
        _preflight(overlong, config, monkeypatch)

    invalid_budget = _clone(source, tmp_path / "invalid-budget")
    path = invalid_budget / "budget.json"
    budget = json.loads(path.read_text())
    budget["max_spend_usd"] = 0.1
    path.write_text(_json(budget))
    with pytest.raises(ValueError, match="budget is not frozen"):
        _preflight(invalid_budget, config, monkeypatch)

    unpaired = _clone(source, tmp_path / "unpaired")
    path = unpaired / "layered/train.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    tokenizer, _ = load_pinned_tokenizer(MODEL_DIR, ROOT / "environment.json")
    rows[0] = _row(5000, "normal", "layered", "train", tokenizer)
    path.write_text("".join(_json(row) + "\n" for row in rows))
    manifest_path = unpaired / "layered/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["train.jsonl"]["sha256"] = _sha(path.read_bytes())
    manifest_path.write_text(_json(manifest) + "\n")
    with pytest.raises(ValueError, match="A/B packs differ"):
        _preflight(unpaired, config, monkeypatch)
