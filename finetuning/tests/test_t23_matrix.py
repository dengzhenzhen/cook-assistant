"""T23 model separation gates; self-authored fixtures are not Gold or training."""

import hashlib
from copy import deepcopy
from pathlib import Path

import pytest

from recipe_distillation.ablation_execution import run_paired_ablation
from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.rag_index import IndexConfig
from recipe_distillation.rag_routing import RoutingConfig, _token_count, route_request
from recipe_distillation.t23_matrix import (
    _input,
    compare_four_arm_matrices,
    ordered_source_evidence,
)


def _config(model: str) -> BaselineConfig:
    return BaselineConfig(model=model, model_revision="pinned-test-revision",
                          endpoint="http://127.0.0.1:1/v1", temperature=0, seed=11,
                          max_tokens=16, timeout_seconds=2)


def _run(tmp_path, model: str, **kwargs):
    return run_paired_ablation(
        stage="validation", database=None, pack_dirs={}, review_files={},
        gold_dir=None, index_dir=tmp_path / "index", catalog=tmp_path / "catalog",
        tokenizer_dir=tmp_path / "model", environment=tmp_path / "profile",
        baseline=_config(model), routing=RoutingConfig(), runner_factory=None,
        variant="base", output_root=tmp_path / "output", version="fixture",
        **kwargs,
    )


def test_strict_t16_default_rejects_comparison_model_before_any_input(tmp_path: Path):
    with pytest.raises(ValueError, match="separately pinned student model"):
        _run(tmp_path, "Qwen/Qwen3.5-0.8B")


def test_t23_comparison_model_reaches_reviewed_validation_gate(tmp_path: Path):
    with pytest.raises(ValueError, match="both independently reviewed"):
        _run(tmp_path, "Qwen/Qwen3.5-0.8B",
             expected_model="Qwen/Qwen3.5-0.8B")


def test_t23_comparison_path_rejects_strict_model(tmp_path: Path):
    with pytest.raises(ValueError, match="separately pinned student model"):
        _run(tmp_path, "Qwen/Qwen3-0.6B", expected_model="Qwen/Qwen3.5-0.8B")


def _document(source_id: str, text: str) -> dict:
    return {"document_id": source_id, "source_id": source_id, "source_version": "v1",
            "family_id": "family-" + source_id, "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
            "snippets": [{"start": 0, "end": len(text), "text": text}]}


def _reference(document: dict) -> dict:
    return {"role": "terminology_reference", "source_id": document["source_id"],
            "source_version": document["source_version"], "family_id": document["family_id"],
            "raw_hash": document["raw_hash"], "start": 0,
            "end": len(document["snippets"][0]["text"])}


def test_ordered_rag_evidence_binds_exact_chunk_content_and_order():
    first, second = _document("a", "番茄先切"), _document("b", "鸡蛋搅匀")
    refs = [_reference(first), _reference(second)]
    evidence = ordered_source_evidence(refs, [first, second])
    assert [item["document_id"] for item in evidence] == ["a", "b"]
    assert [item["content_sha256"] for item in evidence] == [
        hashlib.sha256(value.encode()).hexdigest() for value in ("番茄先切", "鸡蛋搅匀")]
    assert ordered_source_evidence(refs[::-1], [first, second]) != evidence
    with pytest.raises(ValueError, match="not an indexed chunk"):
        ordered_source_evidence([{**refs[0], "start": 1}], [first, second])
    with pytest.raises(ValueError, match="reviewed index"):
        ordered_source_evidence([{**refs[0], "raw_hash": "claimed"}], [first, second])


def test_cross_model_rag_input_detects_changed_chunk_and_terminal_state():
    first, second = _document("a", "番茄先切"), _document("b", "鸡蛋搅匀")
    row = {"request_id": "fixture-case", "route": "direct", "mode": "retrieve_by_name",
           "request": {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"},
           "gold": {"kind": "non_success"}, "strata": ["normal"],
           "challenge_tags": [], "routing": {"state": "ready",
           "model_messages_sha256": "a" * 64}, "used_sources": [
               _reference(first), _reference(second)], "final_result": {"status": "failed"}}
    left = _input(row, "base_rag", "direct", [first, second])
    right = _input({**row, "used_sources": row["used_sources"][::-1]},
                   "base_rag", "direct", [first, second])
    assert left["identity"] == right["identity"]
    assert left["used_sources"] != right["used_sources"]
    with pytest.raises(ValueError, match="lacks actual message hash"):
        _input({**row, "routing": {"state": "ready"}}, "base_rag", "direct",
               [first, second])
    with pytest.raises(ValueError, match="terminal RAG route"):
        _input({**row, "routing": {"state": "unknown_name"}}, "base_rag", "direct",
               [first, second])


def test_cross_model_pairing_keeps_both_tokenizers_and_detects_rag_change(monkeypatch, tmp_path):
    from recipe_distillation.ablation import GROUPS, ROUTES

    document = _document("reviewed-source", "切好番茄")
    cases = {}
    specs = {}
    reports = {}
    for model_key, model_name in (("strict_0_6b", "Qwen/Qwen3-0.6B"),
                                  ("comparison_0_8b", "Qwen/Qwen3.5-0.8B")):
        specs[model_key] = {"model_key": model_key, "runs": {}}
        reports[model_key] = {"stage": "validation", "dataset_sha256": "same-data",
                              "rules_provenance": {"sha256": "same-rules"},
                              "case_count": 1, "gold_version": None, "blockers": [],
                              "runs": {}}
        for group in GROUPS:
            key = f"{model_key}/{group}"
            specs[model_key]["runs"][group] = {"directory": key}
            reports[model_key]["runs"][group] = {"manifest_sha256": key}
            binding = {"dataset_role": "validation", "dataset_sha256": "same-data",
                       "backend_sha256": "same-runner", "prompt_sha256": "rag" if
                       group.endswith("rag") else "base", "decoding_sha256": "same-decoding",
                       "model_input_policy": "rag_index" if group.endswith("rag") else
                       "request_only_base", "index_sha256": "same-index" if
                       group.endswith("rag") else None,
                       "tokenizer_sha256": model_key + "-tokenizer"}
            rows = {}
            for route in ROUTES:
                row = {"request_id": "same-case", "route": route,
                       "mode": "retrieve_by_name",
                       "request": {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"},
                       "gold": {"kind": "non_success"}, "strata": ["normal"],
                       "challenge_tags": [], "source_text": None}
                if group.endswith("rag"):
                    row.update({"routing": {"state": "ready",
                                              "model_messages_sha256": "a" * 64},
                                "used_sources": [_reference(document)],
                                "final_result": {"status": "failed"}})
                rows[route] = [row]
            cases[key] = {"manifest_sha256": key, "binding": binding,
                          "manifest": {"config": {"model": model_name}}, "rows": rows}
    monkeypatch.setattr("recipe_distillation.t23_matrix.compare",
                        lambda spec: reports[spec["model_key"]])
    monkeypatch.setattr("recipe_distillation.t23_matrix._read_run",
                        lambda path, _reviews: cases[str(path)])
    monkeypatch.setattr("recipe_distillation.t23_matrix.load_index",
                        lambda _path: ([document], None, {"purpose": "experiment",
                            "experiment_eligible": True, "documents_sha256": "same-index"}))
    result = compare_four_arm_matrices(specs["strict_0_6b"],
                                       specs["comparison_0_8b"], tmp_path)
    assert result["paired_arm_rows"] == 8
    assert result["comparable_arm_rows"] == 8
    assert result["winner"] is None
    for group in ("base_rag", "finetuned_rag"):
        changed = deepcopy(cases[f"comparison_0_8b/{group}"])
        changed["rows"]["direct"][0]["routing"]["model_messages_sha256"] = "b" * 64
        cases[f"comparison_0_8b/{group}"] = changed
    result = compare_four_arm_matrices(specs["strict_0_6b"],
                                       specs["comparison_0_8b"], tmp_path)
    assert result["status"] == "BLOCKED"
    assert result["input_mismatches"] == [
        {"case_id": "same-case", "group": group, "route": "direct",
         "fields": ["messages_sha256"]} for group in ("base_rag", "finetuned_rag")]


def test_qwen35_batchencoding_counts_token_ids_and_blocks_long_prompt():
    class BatchEncodingToy:
        def apply_chat_template(self, _chat, **kwargs):
            assert kwargs == {"tokenize": True, "add_generation_prompt": True}
            return {"input_ids": list(range(2657)), "attention_mask": [1] * 2657}

    tokenizer = BatchEncodingToy()
    assert _token_count(tokenizer, [{"role": "user", "content": "短"}],
                        model="Qwen/Qwen3.5-0.8B") == 2657
    result = route_request({"mode": "extract_text", "text": "鸡蛋2个"}, "direct", [], {},
                           IndexConfig(purpose="runtime"), RoutingConfig(max_prompt_tokens=256),
                           tokenizer, model="Qwen/Qwen3.5-0.8B")
    assert result["state"] == "prompt_over_budget"
    assert result["prompt_tokens"] == 2657
    assert result["messages"] is None
