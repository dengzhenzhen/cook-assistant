"""Self-authored T14 routing fixtures; no real Gold or approved KB exists here."""

import copy
import hashlib
import json
from pathlib import Path

import pytest

from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.rag_index import IndexConfig, document_from_review
from recipe_distillation.rag_routing import (
    RoutingConfig,
    evaluate_base_and_rag,
    route_request,
    run_rag_baseline,
)
from recipe_distillation.split_pack import alias_map

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())
ALIASES, _ = alias_map(Path(__file__).resolve().parents[1] / "catalog/seeds.csv")


class FakeTokenizer:
    def apply_chat_template(self, chat, **_):
        return list("".join(item["content"] for item in chat).encode())


def document(source_id="source", version=1):
    text = PAIR["source_text"]
    row = {"request_sha256": hashlib.sha256(source_id.encode()).hexdigest(),
           "source": {"source_id": source_id, "source_version": version,
                      "family_id": source_id, "raw_hash": hashlib.sha256(text.encode()).hexdigest()},
           "final": {"kind": "recipe", "route": "direct", "output": copy.deepcopy(PAIR["direct"])}}
    return document_from_review(row, text, IndexConfig(purpose="runtime"), ALIASES)


def routing(request, docs, route="direct", selected=None, **config):
    return route_request(request, route, docs, ALIASES, IndexConfig(purpose="runtime"),
                         RoutingConfig(max_prompt_tokens=16384, **config), FakeTokenizer(),
                         selected_source=selected)


def test_full_text_keeps_user_fact_source_and_only_terminology_references():
    user_text = "番茄炒蛋：鸡蛋1个，炒2分钟。"
    doc = document()
    doc["ingredients"].append("猪肉")
    result = routing({"mode": "extract_text", "text": user_text}, [doc])
    assert result["state"] == "ready" and result["source_text"] == user_text
    payload = json.loads(result["messages"][1]["content"])
    assert payload["source_text"] == user_text
    assert payload["retrieval_context"]
    assert all(ref["role"] == "terminology_reference" and "猪肉" not in ref["terms"]
               and "quantity" not in ref for ref in payload["retrieval_context"])
    assert result["prompt_token_delta"] > 0


def test_name_only_exact_alias_uses_reviewed_full_source_and_provenance():
    doc = document()
    result = routing({"mode": "retrieve_by_name", "dish_name": "西红柿炒鸡蛋"}, [doc])
    assert result["state"] == "ready" and result["source_text"] == PAIR["source_text"]
    payload = json.loads(result["messages"][1]["content"])
    assert payload["source_text"] == PAIR["source_text"]
    assert result["selected_reviewed_recipe"]["name"] == "番茄炒蛋"
    assert result["used_sources"] == [{"role": "selected_recipe_source", "source_id": "source",
        "source_version": 1, "family_id": "source", "raw_hash": doc["raw_hash"],
        "start": 0, "end": len(PAIR["source_text"])}]
    small_reference = routing({"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"},
                              [doc], max_reference_chars=100)
    assert small_reference["source_text"] == PAIR["source_text"]
    assert small_reference["used_sources"] == result["used_sources"]
    assert json.loads(small_reference["messages"][1]["content"])["retrieval_context"] == [
        result["used_sources"][0]]
    assert json.loads(small_reference["messages"][1]["content"])["retrieval_context"][0][
        "source_version"] == 1


def test_same_name_versions_need_explicit_selection_and_unknown_offline_refuses():
    docs = [document("one"), document("two")]
    request = {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"}
    ambiguous = routing(request, docs)
    assert ambiguous["state"] == "ambiguous_versions"
    assert ambiguous["terminal_result"]["error_code"] == "ambiguous_source"
    assert ambiguous["messages"] is None
    selected = routing(request, docs, selected=("two", 1))
    assert selected["used_sources"][0]["source_id"] == "two"
    unknown = routing({"mode": "retrieve_by_name", "dish_name": "月球烤云"}, docs,
                      search_enabled=True, offline=True)
    assert unknown["terminal_result"]["error_code"] == "source_not_found"
    assert "offline" in unknown["terminal_result"]["message"]


def test_prompt_budget_blocks_without_truncating_full_source():
    result = route_request({"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"}, "layered",
                           [document()], ALIASES, IndexConfig(purpose="runtime"),
                           RoutingConfig(max_prompt_tokens=256), FakeTokenizer())
    assert result["state"] == "prompt_over_budget" and result["messages"] is None
    assert result["terminal_result"]["error_code"] == "validation_failed"


def test_base_rag_pairs_use_same_gold_case_but_different_model_inputs():
    doc = document()
    gold = {"request_sha256": "a" * 64, "request": {"mode": "retrieve_by_name",
            "dish_name": "番茄炒蛋"}, "source": {"source_id": "gold", "source_version": 1},
            "strata": ["normal"], "challenge_tags": [], "final": {"kind": "recipe",
                "route": "direct", "output": copy.deepcopy(PAIR["direct"]),
                "metrics": {"ingredient_entities": [], "quantity_units": [],
                            "durations": [], "critical_edges": []}}}
    observed = []

    def runner(chat, route, case_id):
        observed.append((route, case_id, json.loads(chat[1]["content"])["source_text"]))
        return {"content": json.dumps({"contract_version": "1.0",
            "status": "insufficient_information", "error_code": "source_not_found", "recipe": None})}

    config = BaselineConfig(model="self-authored", model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    run = evaluate_base_and_rag([gold], [PAIR["source_text"]], [doc], ALIASES,
                                IndexConfig(purpose="runtime"),
                                RoutingConfig(max_prompt_tokens=16384), config,
                                FakeTokenizer(), runner, dataset_version="self-authored")
    assert len(observed) == 4
    assert {source for _, _, source in observed} == {None, PAIR["source_text"]}
    assert len({case_id for _, case_id, _ in observed}) == 1
    assert run["rows"]["rag_direct"][0]["used_sources"][0]["source_id"] == "source"
    assert run["reports"]["base_direct"]["overall"]["population"]["E"] == 1
    base_perf = run["reports"]["base_direct"]["performance"]["overall"]
    rag_perf = run["reports"]["rag_direct"]["performance"]["overall"]
    assert base_perf["retrieval_latency_ms"]["display"] == "N/A"
    assert rag_perf["retrieval_latency_ms"]["observed"] == 1
    assert rag_perf["prompt_token_delta"]["observed"] == 1
    assert rag_perf["provider_input_tokens"]["display"] == "N/A"


def test_real_rag_baseline_fails_before_model_or_output_without_gold(tmp_path):
    database = tmp_path / "source.sqlite"
    database.write_bytes(b"")
    output = tmp_path / "out"
    config = BaselineConfig(model="fixture", model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    with pytest.raises(ValueError, match="frozen gold manifest is absent"):
        run_rag_baseline(database, tmp_path / "gold", tmp_path / "index",
                         Path(__file__).resolve().parents[1] / "catalog/seeds.csv",
                         tmp_path / "tokenizer", tmp_path / "environment", config,
                         RoutingConfig(), output, "fixture")
    assert not output.exists()
