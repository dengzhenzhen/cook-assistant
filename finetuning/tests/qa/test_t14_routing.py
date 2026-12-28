"""Independent self-authored T14 counterexamples; no real Gold, model, or network."""

import copy
import hashlib
import json
from pathlib import Path

import httpx

from recipe_distillation.evaluation import BaselineConfig, OpenAICompatibleRunner
from recipe_distillation.rag_index import IndexConfig, document_from_review
from recipe_distillation.rag_routing import RoutingConfig, evaluate_base_and_rag, route_request
from recipe_distillation.split_pack import alias_map

ROOT = Path(__file__).resolve().parents[2]
PAIR = json.loads((ROOT / "examples/t07_pair.json").read_text(encoding="utf-8"))
ALIASES, _ = alias_map(ROOT / "catalog/seeds.csv")


class ByteTokenizer:
    def apply_chat_template(self, chat, **_kwargs):
        return list("".join(item["content"] for item in chat).encode())


def _reviewed_document():
    source = PAIR["source_text"]
    row = {
        "request_sha256": "a" * 64,
        "source": {"source_id": "qa-source", "source_version": 1,
                   "family_id": "qa-family", "raw_hash": hashlib.sha256(source.encode()).hexdigest()},
        "final": {"kind": "recipe", "route": "direct", "output": copy.deepcopy(PAIR["direct"])},
    }
    return document_from_review(row, source, IndexConfig(purpose="runtime"), ALIASES)


def test_selected_source_must_remain_auditable_when_reference_budget_is_small():
    document = _reviewed_document()
    routed = route_request(
        {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"}, "direct", [document], ALIASES,
        IndexConfig(purpose="runtime"),
        RoutingConfig(max_reference_chars=100, max_prompt_tokens=16384), ByteTokenizer(),
    )
    assert routed["state"] == "ready"
    assert routed["source_text"] == PAIR["source_text"]
    assert routed["used_sources"] == [{
        "role": "selected_recipe_source", "source_id": "qa-source", "source_version": 1,
        "family_id": "qa-family", "raw_hash": document["raw_hash"],
        "start": 0, "end": len(PAIR["source_text"]),
    }]


def test_selected_source_must_be_identified_to_model_or_refused_when_metadata_does_not_fit():
    routed = route_request(
        {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"}, "direct",
        [_reviewed_document()], ALIASES, IndexConfig(purpose="runtime"),
        RoutingConfig(max_reference_chars=100, max_prompt_tokens=16384), ByteTokenizer(),
    )
    if routed["state"] == "ready":
        payload = json.loads(routed["messages"][1]["content"])
        assert payload["source_text"] == PAIR["source_text"]
        assert any(reference["role"] == "selected_recipe_source" and
                   reference["source_id"] == "qa-source" and reference["source_version"] == 1
                   for reference in payload["retrieval_context"])
        assert payload["retrieval_context"] == routed["used_sources"]
    else:
        assert routed["messages"] is None and routed["terminal_result"] is not None


def test_primary_context_survives_char_budget_but_full_prompt_token_cap_still_refuses():
    document = _reviewed_document()
    request = {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"}
    routed = route_request(request, "direct", [document], ALIASES,
                           IndexConfig(purpose="runtime"),
                           RoutingConfig(max_reference_chars=100, max_prompt_tokens=16384),
                           ByteTokenizer())
    payload = json.loads(routed["messages"][1]["content"])
    assert payload["source_text"] == PAIR["source_text"]
    assert payload["retrieval_context"] == routed["used_sources"]
    assert len(json.dumps(payload["retrieval_context"], ensure_ascii=False)) > 100
    over_budget = route_request(request, "direct", [document], ALIASES,
                                IndexConfig(purpose="runtime"),
                                RoutingConfig(max_reference_chars=100, max_prompt_tokens=256),
                                ByteTokenizer())
    assert over_budget["state"] == "prompt_over_budget"
    assert over_budget["messages"] is None and over_budget["source_text"] is None
    assert over_budget["terminal_result"]["error_code"] == "validation_failed"


def test_offline_local_runner_does_not_select_environment_proxy(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:38081")
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.delenv("ALL_PROXY", raising=False)
    selected_proxies = []

    def blocked_proxy_transport(self, proxy, **_kwargs):
        selected_proxies.append(str(proxy.url))
        return httpx.MockTransport(lambda _request: httpx.Response(503))

    def blocked_direct_transport(self, _request):
        return httpx.Response(503)

    monkeypatch.setattr(httpx.Client, "_init_proxy_transport", blocked_proxy_transport)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked_direct_transport)
    config = BaselineConfig(model="qa-model", model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:38082/v1")
    with OpenAICompatibleRunner(config) as runner:
        assert runner.client.follow_redirects is False
        runner([], "direct", "qa-case")
    assert selected_proxies == []


def test_local_runner_refuses_redirect_and_model_identity_mismatch():
    config = BaselineConfig(model="qa-model", model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:38082/v1")
    calls = []

    def redirect(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://example.invalid/secret"})

    with httpx.Client(transport=httpx.MockTransport(redirect), follow_redirects=False) as client:
        result = OpenAICompatibleRunner(config, client)([], "direct", "qa-case")
    assert result["error"] == "inference_failed"
    assert calls == ["http://127.0.0.1:38082/v1/chat/completions"]

    def wrong_model(_request):
        return httpx.Response(200, json={"model": "other-model", "choices": [{
            "message": {"content": "{}"}}], "usage": {"prompt_tokens": 5,
                                                       "completion_tokens": 2}})

    with httpx.Client(transport=httpx.MockTransport(wrong_model)) as client:
        result = OpenAICompatibleRunner(config, client)([], "direct", "qa-case")
    assert result["error"] == "inference_failed"
    assert result["response_model"] == "other-model"
    assert "content" not in result


def test_paired_performance_slices_keep_router_refusals_in_missing_denominators():
    positive = {"request_sha256": "b" * 64,
                "request": {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"},
                "source": {"source_id": "gold-source", "source_version": 1},
                "strata": ["normal"], "challenge_tags": [],
                "final": {"kind": "recipe", "route": "direct", "output": PAIR["direct"],
                          "metrics": {"ingredient_entities": [], "quantity_units": [],
                                      "durations": [], "critical_edges": []}}}
    negative = {"request_sha256": "c" * 64,
                "request": {"mode": "retrieve_by_name", "dish_name": "未知自编菜"},
                "source": None, "strata": ["unseen_name"], "challenge_tags": [],
                "final": {"kind": "non_success", "expected_status": "insufficient_information",
                          "expected_error_code": "source_not_found", "metrics": {
                              "ingredient_entities": [], "quantity_units": [],
                              "durations": [], "critical_edges": []}}}
    observed = []

    def runner(chat, route, case_id):
        observed.append((route, case_id, json.loads(chat[1]["content"])["source_text"]))
        return {"content": json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                                       "error_code": "source_not_found", "recipe": None}),
                "latency_ms": 3.5, "usage": {"prompt_tokens": 12, "completion_tokens": 4}}

    config = BaselineConfig(model="fixture", model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:38082/v1")
    run = evaluate_base_and_rag([positive, negative], [PAIR["source_text"], None],
                                [_reviewed_document()], ALIASES, IndexConfig(purpose="runtime"),
                                RoutingConfig(max_reference_chars=100, max_prompt_tokens=16384),
                                config, ByteTokenizer(), runner, dataset_version="self-authored")
    assert len(observed) == 6  # Four base calls; known-source RAG calls only.
    for route in ("direct", "layered"):
        report = run["reports"]["rag_" + route]["performance"]
        assert report["overall"]["N"] == 2
        assert report["overall"]["model_latency_ms"]["observed"] == 1
        assert report["overall"]["model_latency_ms"]["missing"] == 1
        assert report["overall"]["retrieval_latency_ms"]["observed"] == 2
        assert report["overall"]["provider_input_tokens"]["missing"] == 1
        assert report["by_input_class"]["normal"]["N"] == 1
        assert report["by_input_class"]["unseen_name"]["N"] == 1
        assert report["by_mode"]["retrieve_by_name"]["N"] == 2
        assert run["rows"]["rag_" + route][0]["used_sources"][0]["source_id"] == "qa-source"
        assert run["rows"]["rag_" + route][1]["routing"]["state"] == "source_not_found"
