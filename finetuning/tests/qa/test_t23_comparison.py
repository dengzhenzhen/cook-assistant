"""Independent T23 comparison and rules-fingerprint checks; all cases are synthetic."""

import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

import recipe_distillation.metrics_provenance as provenance_module
from recipe_distillation.evaluation import BaselineConfig, evaluate_one, summarize
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.model_comparison import _snapshot, compare_rows
from recipe_distillation.rag_index import IndexConfig
from recipe_distillation.rag_routing import RoutingConfig, evaluate_base_and_rag
from recipe_distillation.source_support import review_queue

ROOT = Path(__file__).resolve().parents[3]


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def cloned_rules(tmp_path, monkeypatch):
    original = rules_provenance()
    for name in original["files"]:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    monkeypatch.setattr(provenance_module, "ROOT", tmp_path)
    assert rules_provenance() == original  # Stable across checkout roots with identical rules.
    return tmp_path, original


def test_rules_fingerprint_changes_with_scored_file_but_not_document_head(cloned_rules):
    root, original = cloned_rules
    document = root / "docs/README.md"
    document.parent.mkdir(parents=True, exist_ok=True)
    document.write_text("documentation-only change")
    assert rules_provenance() == original
    scored = root / "finetuning/src/recipe_distillation/evaluation.py"
    scored.write_bytes(scored.read_bytes() + b"\n# QA changed a scoring rule file\n")
    assert rules_provenance()["sha256"] != original["sha256"]


@pytest.mark.parametrize("path", [
    "finetuning/src/recipe_distillation/split_pack.py",
    "finetuning/prompts/t11-system-v2.txt",
    "backend/cook_scheduler/engine.py",
])
def test_rules_fingerprint_covers_active_scoring_and_prompt_dependencies(cloned_rules, path):
    root, original = cloned_rules
    dependent = root / path
    dependent.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / path, dependent)
    dependent.write_bytes(dependent.read_bytes() + b"\nQA-revision")
    assert rules_provenance()["sha256"] != original["sha256"]


def test_old_and_stale_baseline_rules_are_rejected_before_comparison(tmp_path):
    directory = tmp_path / "baseline"
    directory.mkdir()
    manifest = {"config": {}, "files": {}}
    (directory / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="absent or stale"):
        _snapshot(directory, "g" * 64, "synthetic", "Qwen/Qwen3-0.6B", "revision")
    manifest["rules_provenance"] = {**rules_provenance(), "sha256": "0" * 64}
    (directory / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="absent or stale"):
        _snapshot(directory, "g" * 64, "synthetic", "Qwen/Qwen3-0.6B", "revision")


def test_t12_t14_rows_reports_and_source_review_templates_share_current_fingerprint():
    gold, runs = _gold_and_runs()
    rule = rules_provenance()
    row = runs["strict_0_6b"]["direct"][0]
    assert row["rules_sha256"] == rule["sha256"]
    assert summarize([row], dataset_version="synthetic", config={})["rules_provenance"] == rule
    queue = review_queue({"direct": [row]}, dataset_version="synthetic",
                         evaluation_manifest_sha256="f" * 64)
    assert all(record["rules_sha256"] == rule["sha256"] for record in queue)
    baseline = BaselineConfig(model="fixture", model_revision="fixture", seed=1,
                              endpoint="http://127.0.0.1:9999/v1")
    rag = evaluate_base_and_rag([gold], [None], [], {}, IndexConfig(purpose="runtime"),
                                RoutingConfig(), baseline, ByteTokenizer(1),
                                lambda *_: {"content": row["raw_content"]},
                                dataset_version="synthetic")
    assert rag["reports"]["rag_direct"]["rules_provenance"] == rule
    assert rag["rows"]["rag_direct"][0]["rules_sha256"] == rule["sha256"]


class ByteTokenizer:
    def __init__(self, multiplier):
        self.multiplier = multiplier

    def apply_chat_template(self, chat, **_kwargs):
        return list(range(len("".join(item["content"] for item in chat).encode()) * self.multiplier))

    def __call__(self, text, **_kwargs):
        return {"input_ids": list(range(len(text.encode()) * self.multiplier))}


def _gold_and_runs():
    request = {"mode": "retrieve_by_name", "dish_name": "自编未知菜"}
    gold = {"request_sha256": "a" * 64, "request": request, "source": None,
            "strata": ["unseen_name"], "challenge_tags": [],
            "final": {"kind": "non_success", "expected_status": "insufficient_information",
                      "expected_error_code": "source_not_found", "metrics": {
                          "ingredient_entities": [], "quantity_units": [],
                          "durations": [], "critical_edges": []}}}
    content = json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                          "error_code": "source_not_found", "recipe": None})
    runs = {}
    for model in ("strict_0_6b", "comparison_0_8b"):
        runs[model] = {route: [evaluate_one(gold, None, route,
            lambda *_: {"content": content, "finish_reason": "stop",
                        "usage": {"prompt_tokens": 20, "completion_tokens": 8},
                        "latency_ms": 3.0}, input_policy="request_only_base")]
            for route in ("direct", "layered")}
    return gold, runs


def test_different_tokenizers_get_separate_common_coverage_buckets():
    gold, runs = _gold_and_runs()
    tokenizers = {"strict_0_6b": ByteTokenizer(1), "comparison_0_8b": ByteTokenizer(2)}
    profiles = {"strict_0_6b": {"max_prompt_tokens": 100000,
                                 "template_enable_thinking_false": True},
                "comparison_0_8b": {"max_prompt_tokens": 1,
                                      "template_enable_thinking_false": False}}
    report = compare_rows([gold], runs, tokenizers, profiles, dataset_version="synthetic")
    assert report["case_count"] == 1 and report["paired_case_routes"] == 2
    assert report["length_buckets"]["strict_0_6b_only"] == 2
    assert report["winner"] is None
    assert report["strict_0_6b_delivery_conclusion"] == "NOT_RUN_NO_RELEASE_DECISION"
    assert report["cases"][0]["models"]["comparison_0_8b"]["prompt_tokens_local"] > (
        report["cases"][0]["models"]["strict_0_6b"]["prompt_tokens_local"])
    changed = copy.deepcopy(runs)
    changed["comparison_0_8b"]["direct"][0]["source_text"] = "Gold oracle source leak"
    with pytest.raises(ValueError, match="frozen Gold"):
        compare_rows([gold], changed, tokenizers, profiles, dataset_version="synthetic")


def test_output_length_truncation_is_visible_in_paired_report():
    gold, runs = _gold_and_runs()
    runs["strict_0_6b"]["direct"][0]["finish_reason"] = "length"
    tokenizers = {"strict_0_6b": ByteTokenizer(1), "comparison_0_8b": ByteTokenizer(2)}
    profiles = {model: {"max_prompt_tokens": 100000,
                        "template_enable_thinking_false": model == "strict_0_6b"}
                for model in tokenizers}
    report = compare_rows([gold], runs, tokenizers, profiles, dataset_version="synthetic")
    assert report["cases"][0]["models"]["strict_0_6b"]["output_truncated"] is True
