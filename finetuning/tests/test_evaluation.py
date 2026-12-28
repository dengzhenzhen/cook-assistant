"""Self-authored T12 arithmetic fixtures; none represents a real Gold baseline."""

import copy
import json
from pathlib import Path

import httpx
import pytest

import recipe_distillation.evaluation as evaluation_module
from recipe_distillation.evaluation import (
    BaselineConfig,
    OpenAICompatibleRunner,
    _canonical_quantity,
    _layer_counts,
    _numeric_counts,
    evaluate_one,
    paired_evaluate,
    run_baseline,
    summarize,
)

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())


def test_canonical_quantity_uses_decimal_value_across_registered_units():
    assert _canonical_quantity("0.5kg") == _canonical_quantity("500g")
    assert _canonical_quantity("2.0g") == _canonical_quantity("2g")


def gold_positive(case="a", source=None):
    return {"request_sha256": case * 64, "source": source,
            "request": {"mode": "extract_text", "text": PAIR["source_text"]},
            "strata": ["normal"], "challenge_tags": [],
            "final": {"kind": "recipe", "route": "direct", "expected_status": "success",
                      "output": copy.deepcopy(PAIR["direct"]),
                      "metrics": {"ingredient_entities": [{"normalized_value": item["name"]}
                                                          for item in PAIR["direct"]["recipe"]["ingredients"]],
                                  "quantity_units": [], "durations": [], "critical_edges": []}}}


def gold_negative(case="b"):
    return {"request_sha256": case * 64, "source": None,
            "request": {"mode": "retrieve_by_name", "dish_name": "无来源自编菜"},
            "strata": ["insufficient"], "challenge_tags": ["unseen_name"],
            "final": {"kind": "non_success", "expected_status": "insufficient_information",
                      "expected_error_code": "source_not_found", "metrics": {
                          "ingredient_entities": [], "quantity_units": [], "durations": [],
                          "critical_edges": []}}}


def test_empty_and_refused_eligible_have_fixed_denominators_and_fn():
    empty = summarize([], dataset_version="self-authored", config={})["overall"]
    assert empty["population"] == {"N": 0, "E": 0, "A": 0, "F": 0}
    assert empty["raw"]["json_parseability"]["display"] == "N/A"
    refused = evaluate_one(gold_positive(), PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                               "error_code": "incomplete_source", "recipe": None})})
    report = summarize([refused], dataset_version="self-authored", config={})["overall"]
    assert report["population"] == {"N": 1, "E": 1, "A": 0, "F": 0}
    assert report["raw"]["ingredient_entities"]["fn"] == len(
        PAIR["direct"]["recipe"]["ingredients"])
    assert report["final"]["ingredient_entities"]["fn"] == len(
        PAIR["direct"]["recipe"]["ingredients"])
    assert report["automatic_pass_per_E"]["denominator"] == 1


def test_negative_recognition_malformed_and_timeout_remain_in_n():
    gold = gold_negative()
    valid = evaluate_one(gold, None, "layered", lambda *_: {"content": json.dumps({
        "contract_version": "1.0", "status": "insufficient_information",
        "error_code": "source_not_found", "recipe": None})})
    malformed = evaluate_one({**gold, "request_sha256": "c" * 64}, None, "layered",
                             lambda *_: {"content": "{bad"})
    timed = evaluate_one({**gold, "request_sha256": "d" * 64}, None, "layered",
                         lambda *_: {"error": "timeout", "usage": None})
    report = summarize([valid, malformed, timed], dataset_version="self-authored",
                       config={})["overall"]
    assert report["population"]["N"] == 3
    assert report["raw"]["json_parseability"]["numerator"] == 1
    assert report["insufficient_recognition"] == pytest.approx({
        "numerator": 1, "denominator": 3, "value": 1 / 3,
        "ci95": report["insufficient_recognition"]["ci95"]})
    assert timed["usage"] is None and timed["final_result"]["error_code"] == "timeout"


def test_paired_same_decoding_keeps_source_distinct_case_ids_and_raw_output():
    one = gold_positive("e", {"source_id": "s1", "source_version": 1})
    two = gold_positive("e", {"source_id": "s2", "source_version": 1})
    calls = []

    def runner(chat, route, case_id):
        calls.append((route, case_id, chat))
        return {"content": json.dumps(PAIR[route], ensure_ascii=False),
                "response_model": "self-authored", "usage": {"prompt_tokens": 12,
                    "completion_tokens": 5, "reasoning_content": "secret"}, "latency_ms": 2.5}

    run = paired_evaluate([one, two], [PAIR["source_text"]] * 2, runner,
                          dataset_version="self-authored", config={"seed": 1})
    assert len(run["paired"]) == 2
    assert len({item["case_id"] for item in run["paired"]}) == 2
    assert [row["request_id"] for row in run["rows"]["direct"]] == [
        row["request_id"] for row in run["rows"]["layered"]]
    assert all(row["raw_content"] and row["usage"] == {
        "prompt_tokens": 12, "completion_tokens": 5} for row in run["rows"]["direct"])
    assert all("response_schema_json" in chat[1]["content"] for _, _, chat in calls)


def test_numeric_equivalent_units_and_missing_values():
    gold = gold_positive()
    gold["final"]["metrics"]["quantity_units"] = [{"field_path": "ingredients[0].quantity",
                                                   "state": "explicit", "normalized_value": "1000克"}]
    recipe = copy.deepcopy(PAIR["expected_recipe"])
    recipe["ingredients"][0]["quantity"] = "1"
    recipe["ingredients"][0]["unit"] = "kg"
    row = {"gold": gold["final"], "raw_recipe": recipe, "final_recipe": None}
    rates = _numeric_counts([row], "raw")
    assert rates["quantity_unit"]["value"] == 1
    assert rates["combined"]["value"] == 1
    assert _numeric_counts([row], "final")["combined"]["numerator"] == 0


def test_critical_edge_is_missed_on_refusal_and_slice_denominator_stays_visible():
    gold = gold_positive()
    gold["final"]["metrics"]["critical_edges"] = [{"normalized_value": "cut->fry"}]
    row = evaluate_one(gold, PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                               "error_code": "incomplete_source", "recipe": None})})
    report = summarize([row], dataset_version="self-authored", config={})
    missed = report["overall"]["final"]["critical_missed_edges"]
    assert missed["numerator"] == missed["denominator"] == 1
    assert report["slices"]["mode"]["extract_text"]["population"]["E"] == 1
    assert report["slices"]["input_class"]["normal"]["population"]["N"] == 1


def test_unsupported_field_count_per_request_can_exceed_one_without_rate_error():
    gold = gold_positive()
    row = evaluate_one(gold, PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps(PAIR["direct"], ensure_ascii=False), "fallback": True,
        "fallback_outcome": "failed"})
    row["raw_recipe"]["ingredients"].append({"name": "凭空食材", "quantity": "5", "unit": "克"})
    report = summarize([row], dataset_version="self-authored", config={})["overall"]
    extra = report["raw"]["unsupported_assertions_per_request"]
    assert extra["unsupported_fields"] >= 2 and extra["requests"] == 1
    assert extra["value"] >= 2
    assert report["population"]["F"] == 1
    assert report["fallback_success_per_F"]["numerator"] == 0


def test_real_baseline_gate_blocks_before_output_or_http(tmp_path):
    database = tmp_path / "source.sqlite"
    database.write_bytes(b"")
    output = tmp_path / "baseline"
    config = BaselineConfig.model_validate_json((Path(__file__).resolve().parents[1]
        / "configs/t12-baseline-v1.json").read_text())
    with pytest.raises(ValueError, match="frozen gold manifest is absent"):
        run_baseline(database, tmp_path / "gold", config, output, "self-authored")
    assert not output.exists()
    with pytest.raises(ValueError, match="loopback"):
        BaselineConfig.model_validate({**config.model_dump(), "endpoint": "https://remote.example/v1"})


def test_reasoning_text_is_redacted_from_persisted_sample():
    row = evaluate_one(gold_negative(), None, "direct", lambda *_: {
        "content": '<think>private chain</think>{"status":"insufficient_information"}'})
    assert row["raw_content"] is None and row["raw_object"] is None
    assert row["redacted_reasoning_sha256"] is not None
    assert "private chain" not in json.dumps(row)


def test_raw_field_score_survives_unrelated_evidence_conversion_failure():
    gold = gold_positive()
    gold["final"]["metrics"]["quantity_units"] = [{"field_path": "ingredients[0].quantity",
        "state": "explicit", "normalized_value": "2个"}]
    output = copy.deepcopy(PAIR["direct"])
    output["claims"][0]["evidence"][0]["quote"] = "wrong quote"
    row = evaluate_one(gold, PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps(output, ensure_ascii=False)})
    report = summarize([row], dataset_version="self-authored", config={})["overall"]
    assert row["raw_schema_valid"] and not row["raw_recipe_converted"]
    assert report["raw"]["ingredient_entities"]["tp"] == 2
    assert report["raw"]["explicit_numeric"]["quantity_unit"]["numerator"] == 1
    assert report["final"]["ingredient_entities"]["fn"] == 2


def test_raw_readable_fields_score_when_top_level_claims_missing():
    gold = gold_positive()
    gold["final"]["metrics"]["quantity_units"] = [{"field_path": "ingredients[0].quantity",
        "state": "explicit", "normalized_value": "2个"}]
    output = copy.deepcopy(PAIR["direct"])
    output.pop("claims")
    row = evaluate_one(gold, PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps(output, ensure_ascii=False)})
    report = summarize([row], dataset_version="self-authored", config={})["overall"]
    assert row["raw_parseable"] and not row["raw_schema_valid"] and row["final_recipe"] is None
    assert report["raw"]["ingredient_entities"]["tp"] == 2
    assert report["raw"]["explicit_numeric"]["quantity_unit"]["numerator"] == 1
    assert report["final"]["ingredient_entities"]["fn"] == 2


def test_repeated_same_named_tasks_do_not_collapse_critical_edges(monkeypatch):
    monkeypatch.setattr(evaluation_module, "_gold_recipe", lambda _: {"ingredients": [], "tasks": []})
    gold_output = {"recipe": {"ingredients": [], "tasks": [{"id": "prep-1", "name": "搅拌"},
                                        {"id": "prep-2", "name": "搅拌"},
                                        {"id": "cook", "name": "加热", "dependencies": ["prep-1"]}]}}
    predicted = copy.deepcopy(gold_output)
    predicted["recipe"]["tasks"][2]["dependencies"] = ["prep-2"]
    row = {"gold": {"kind": "recipe", "output": gold_output, "route": "direct",
                    "metrics": {"ingredient_entities": [], "quantity_units": [],
                                "durations": [], "critical_edges": [{"normalized_value": "prep-1->cook"}]}},
           "source_text": "自编", "raw_recipe": {"ingredients": [], "tasks": []},
           "final_recipe": None, "raw_object": predicted, "route": "direct"}
    assert _layer_counts([row], "raw")["critical_missed_edges"]["numerator"] == 1
    gold_output["claims"] = [
        {"path": "tasks[0].name", "evidence": [{"start": 0, "end": 2, "quote": "搅拌"}]},
        {"path": "tasks[1].name", "evidence": [{"start": 5, "end": 7, "quote": "搅拌"}]}]
    predicted = copy.deepcopy(gold_output)
    predicted["recipe"]["tasks"][0]["id"] = "generated-a"
    predicted["recipe"]["tasks"][1]["id"] = "generated-b"
    predicted["recipe"]["tasks"][2]["id"] = "generated-c"
    predicted["recipe"]["tasks"][2]["dependencies"] = ["generated-a"]
    row["raw_object"] = predicted
    assert _layer_counts([row], "raw")["critical_missed_edges"]["numerator"] == 0


def test_missing_usage_is_reported_without_faking_zero_tokens():
    row = evaluate_one(gold_positive(), PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps(PAIR["direct"], ensure_ascii=False), "latency_ms": 1.5})
    report = summarize([row], dataset_version="self-authored", config={})["overall"]
    assert row["usage"] is None
    assert report["usage_missing_requests"] == 1
    assert report["usage_missing_successful_calls"] == 1
    assert report["usage_coverage"]["value"] == 0


def test_name_only_base_prompt_has_no_hidden_gold_source():
    gold = gold_positive()
    gold["request"] = {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"}
    observed = []

    def runner(chat, *_):
        observed.append(json.loads(chat[1]["content"]))
        return {"content": json.dumps(PAIR["direct"], ensure_ascii=False)}

    run = paired_evaluate([gold], [None], runner, dataset_version="self-authored",
                          config={"input_policy": "request_only_base"},
                          gold_source_texts=[PAIR["source_text"]],
                          input_policy="request_only_base")
    assert len(observed) == 2 and all(payload["source_text"] is None for payload in observed)
    assert all(row["final_recipe"] is None and row["source_text"] is None
               for rows in run["rows"].values() for row in rows)
    assert run["reports"]["direct"]["overall"]["population"]["E"] == 1
    config = BaselineConfig(model="fixture", model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    with pytest.raises(ValueError, match="loopback"):
        BaselineConfig.model_validate({**config.model_dump(),
                                       "input_policy": "given_source_diagnostic"})


def test_injected_local_mock_transport_records_usage_and_timeout():
    config = BaselineConfig(model="fixture", model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"model": "fixture", "choices": [{"message": {
            "content": "{bad"}, "finish_reason": "stop"}], "usage": {
                "prompt_tokens": 4, "completion_tokens": 1, "reasoning_content": "discard"}})

    with httpx.Client(transport=httpx.MockTransport(handler), trust_env=False) as client:
        row = evaluate_one(gold_positive(), PAIR["source_text"], "direct",
                           OpenAICompatibleRunner(config, client))
    assert seen[0]["model"] == "fixture" and seen[0]["seed"] == 1
    assert row["usage"] == {"prompt_tokens": 4, "completion_tokens": 1}


@pytest.mark.parametrize("bad", [
    '{"status":"success","status":"failed"}',
    r'{"tasks":[{"id":"a","\u0069d":"b"}]}',
    '{"x":NaN}', '{"x":Infinity}', '{"x":-Infinity}', '{"x":1e9999}',
    '[]', 'null', '"str"', '{"x":' + "[" * 2000 + "1" + "]" * 2000 + "}",
], ids=["duplicate", "nested", "nan", "inf", "negative_inf", "overflow", "array", "null",
        "string", "deep"])
def test_strict_t12_answer_errors_remain_in_denominator(bad):
    row = evaluate_one(gold_positive(), PAIR["source_text"], "direct",
                       lambda *_: {"content": bad})
    assert not row["raw_parseable"] and not row["raw_schema_valid"]
    assert row["raw_object"] is None and row["error_class"] == "invalid_json"
    assert row["final_result"]["error_code"] == "validation_failed"
    overall = summarize([row], dataset_version="fixture", config={})["overall"]
    assert overall["population"] == {"N": 1, "E": 1, "A": 0, "F": 0}
    assert overall["raw"]["json_parseability"]["denominator"] == 1


@pytest.mark.parametrize("fragment", [
    '"model":"other"', '"metadata":{"a":1,"a":2}', '"latency":NaN',
    '"latency":-1e9999', '"nested":' + "[" * 2000 + "1" + "]" * 2000,
], ids=["duplicate", "nested", "nan", "overflow", "deep"])
def test_strict_t12_outer_ambiguous_response_is_inference_failure(fragment):
    body = '{' + fragment + ',"model":"fixture","choices":[{"message":{"content":"{}"}}]}'
    config = BaselineConfig(model="fixture", model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=body))
    with httpx.Client(transport=transport, trust_env=False) as client:
        row = evaluate_one(gold_positive(), PAIR["source_text"], "direct",
                           OpenAICompatibleRunner(config, client))
    assert row["error_class"] == "inference_failed" and row["raw_content"] is None
    assert row["final_result"]["error_code"] == "inference_failed"


def test_t12_completion_provenance_and_valid_json():
    from recipe_distillation.metrics_provenance import rules_provenance

    assert "backend/service/completion_json.py" in rules_provenance()["files"]
    row = evaluate_one(gold_positive(), PAIR["source_text"], "direct",
                       lambda *_: {"content": json.dumps(PAIR["direct"])})
    assert row["raw_parseable"] and row["raw_schema_valid"]
