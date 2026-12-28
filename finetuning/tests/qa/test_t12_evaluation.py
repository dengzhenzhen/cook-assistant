"""Independent T12 metric and local-runner counterexamples; all labels are self-authored."""

import contextlib
import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

import recipe_distillation.evaluation as evaluation_module
from recipe_distillation.contract import TaskRequest
from recipe_distillation.evaluation import (
    BaselineConfig,
    OpenAICompatibleRunner,
    _canonical_quantity,
    _layer_counts,
    _numeric_counts,
    _rate,
    evaluate_one,
    paired_evaluate,
    run_baseline,
    summarize,
)
from recipe_distillation.gold_review import _request_hash

PAIR = json.loads((Path(__file__).resolve().parents[2] / "examples/t07_pair.json").read_text())


def gold_recipe(source_id="qa-source", strata=None):
    return {"request_sha256": "a" * 64,
            "request": {"mode": "extract_text", "text": PAIR["source_text"]},
            "source": {"source_id": source_id, "source_version": 1},
            "strata": strata or ["normal"], "challenge_tags": [],
            "final": {"kind": "recipe", "route": "direct", "expected_status": "success",
                      "output": copy.deepcopy(PAIR["direct"]),
                      "metrics": {"ingredient_entities": [
                          {"normalized_value": item["name"]}
                          for item in PAIR["direct"]["recipe"]["ingredients"]],
                          "quantity_units": [], "durations": [], "critical_edges": [],
                          "unsupported_additions": []}}}


def refusal(status="insufficient_information", code="incomplete_source"):
    return {"content": json.dumps({"contract_version": "1.0", "status": status,
                                   "error_code": code, "recipe": None})}


def test_fixed_n_e_a_f_and_refused_ingredients_are_fn_not_perfect_f1():
    empty = summarize([], dataset_version="self-authored", config={})["overall"]
    assert empty["population"] == {"N": 0, "E": 0, "A": 0, "F": 0}
    assert empty["automatic_pass_per_N"]["display"] == "N/A"
    rows = []
    for index in range(2):
        gold = gold_recipe(source_id=f"source-{index}")
        rows.append(evaluate_one(gold, PAIR["source_text"], "direct", lambda *_: refusal()))
    report = summarize(rows, dataset_version="self-authored", config={})["overall"]
    assert report["population"] == {"N": 2, "E": 2, "A": 0, "F": 0}
    assert report["automatic_pass_per_N"]["value"] == 0
    assert report["automatic_pass_per_E"]["value"] == 0
    assert report["final"]["ingredient_entities"]["fn"] == 4
    assert report["final"]["ingredient_entities"]["f1"]["value"] == 0
    assert report["final"]["ingredient_entities"]["precision"]["display"] == "N/A"
    assert report["fallback_success_per_F"]["display"] == "N/A"


def test_raw_error_remains_visible_after_final_error_envelope():
    row = evaluate_one(gold_recipe(), PAIR["source_text"], "direct",
                       lambda *_: {"content": "{unparseable"})
    report = summarize([row], dataset_version="self-authored", config={})["overall"]
    assert row["raw_content"] == "{unparseable" and row["raw_object"] is None
    assert row["final_result"]["status"] == "needs_human_review"
    assert row["error_class"] == "invalid_json"
    assert report["raw"]["json_parseability"]["numerator"] == 0
    assert report["final"]["json_parseability"]["numerator"] == 1
    assert report["final"]["recipe_valid_per_N"]["numerator"] == 0


def test_raw_extraction_retains_correct_ingredients_when_evidence_conversion_fails():
    gold = gold_recipe()
    gold["final"]["metrics"]["quantity_units"] = [{
        "field_path": "ingredients[0].quantity", "state": "explicit",
        "normalized_value": "2个"}]
    output = copy.deepcopy(PAIR["direct"])
    output["claims"][0]["evidence"][0]["quote"] = "incorrect source quote"
    row = evaluate_one(gold, PAIR["source_text"], "direct",
                       lambda *_: {"content": json.dumps(output, ensure_ascii=False)})
    report = summarize([row], dataset_version="self-authored", config={})["overall"]
    assert row["raw_parseable"] is True and row["raw_schema_valid"] is True
    assert row["final_recipe"] is None
    assert report["raw"]["ingredient_entities"]["tp"] == 2
    assert report["raw"]["explicit_numeric"]["quantity_unit"]["numerator"] == 1
    assert report["final"]["ingredient_entities"]["fn"] == 2


def test_raw_parseable_missing_claims_still_scores_present_ingredient_fields():
    gold = gold_recipe()
    gold["final"]["metrics"]["quantity_units"] = [{
        "field_path": "ingredients[0].quantity", "state": "explicit",
        "normalized_value": "2个"}]
    output = copy.deepcopy(PAIR["direct"])
    del output["claims"]  # T07 required field absent; recipe.ingredients remain readable.
    row = evaluate_one(gold, PAIR["source_text"], "direct",
                       lambda *_: {"content": json.dumps(output, ensure_ascii=False)})
    report = summarize([row], dataset_version="self-authored", config={})["overall"]
    assert row["raw_parseable"] is True and row["raw_schema_valid"] is False
    assert report["final"]["ingredient_entities"]["fn"] == 2
    assert report["raw"]["ingredient_entities"]["tp"] == 2
    assert report["raw"]["explicit_numeric"]["quantity_unit"]["numerator"] == 1


def test_same_query_different_source_is_two_paired_cases_and_slice_ci():
    first, second = gold_recipe("source-a", ["normal"]), gold_recipe("source-b", ["noisy"])
    run = paired_evaluate([first, second], [PAIR["source_text"]] * 2,
                          lambda *_: refusal(), dataset_version="synthetic-v1", config={"seed": 11})
    assert len({row["case_id"] for row in run["paired"]}) == 2
    assert len(run["rows"]["direct"]) == len(run["rows"]["layered"]) == 2
    for route in ("direct", "layered"):
        report = run["reports"][route]
        assert report["overall"]["population"]["N"] == 2
        assert report["slices"]["mode"]["extract_text"]["population"]["N"] == 2
        assert report["slices"]["input_class"]["normal"]["population"]["N"] == 1
        assert report["slices"]["input_class"]["noisy"]["population"]["N"] == 1
        assert len(report["overall"]["automatic_pass_per_N"]["ci95"]) == 2


def test_unsupported_proxy_never_becomes_manual_source_support_claim():
    row = evaluate_one(gold_recipe(), PAIR["source_text"], "direct",
                       lambda *_: {"content": json.dumps(PAIR["direct"], ensure_ascii=False)})
    row["raw_recipe"]["ingredients"].append({"name": "凭空食材", "quantity": "5", "unit": "克"})
    report = summarize([row], dataset_version="self-authored", config={})
    assert report["overall"]["raw"]["unsupported_assertions_proxy"]["numerator"] >= 2
    assert report["overall"]["raw"]["source_support_manual_review_required"] is True
    assert "proxy" in report["unsupported_additions_method"]


def test_explicit_quantity_unit_and_operation_duration_are_separate_micro_counts():
    gold = gold_recipe()["final"]
    gold["metrics"]["quantity_units"] = [{
        "field_path": "ingredients[0].quantity", "state": "explicit", "normalized_value": "2个"}]
    gold["metrics"]["durations"] = [{
        "field_path": "tasks[2].duration_seconds", "state": "explicit", "normalized_value": "120"}]
    recipe = copy.deepcopy(PAIR["expected_recipe"])
    recipe["ingredients"][0]["unit"] = "只"
    row = {"gold": gold, "raw_recipe": recipe, "final_recipe": None}
    numeric = _numeric_counts([row], "raw")
    assert numeric["quantity"]["numerator"] == 1
    assert numeric["unit"]["numerator"] == 0
    assert numeric["duration"]["numerator"] == 1
    assert numeric["combined"]["numerator"] == 2
    assert numeric["combined"]["denominator"] == 3
    assert _numeric_counts([row], "final")["combined"]["numerator"] == 0


def test_equivalent_decimal_quantities_match_after_unit_conversion():
    assert _canonical_quantity("0.5kg") == _canonical_quantity("500g")
    assert _canonical_quantity("2.0g") == _canonical_quantity("2g")


def test_critical_miss_keeps_distinct_same_named_operations(monkeypatch):
    """A dependency from prep-2 cannot satisfy the Gold prep-1 dependency."""
    empty = {"ingredients": [], "tasks": []}
    monkeypatch.setattr(evaluation_module, "_gold_recipe", lambda _: empty)
    gold_output = {"recipe": {"ingredients": [], "tasks": [
        {"id": "prep-1", "name": "搅拌"}, {"id": "prep-2", "name": "搅拌"},
        {"id": "cook", "name": "加热", "dependencies": ["prep-1"]}]}}
    predicted = copy.deepcopy(gold_output)
    predicted["recipe"]["tasks"][2]["dependencies"] = ["prep-2"]
    row = {"gold": {"kind": "recipe", "output": gold_output, "route": "direct",
                    "metrics": {"ingredient_entities": [], "quantity_units": [], "durations": [],
                                "critical_edges": [{"normalized_value": "prep-1->cook"}]}},
           "source_text": "自编测试", "raw_recipe": empty, "final_recipe": None,
           "raw_object": predicted, "route": "direct"}
    counts = _layer_counts([row], "raw")
    assert counts["critical_missed_edges"] == _rate(1, 1)


def test_same_named_edges_can_match_by_source_span_despite_local_id_rename(monkeypatch):
    empty = {"ingredients": [], "tasks": []}
    monkeypatch.setattr(evaluation_module, "_gold_recipe", lambda _: empty)
    gold_output = {"recipe": {"ingredients": [], "tasks": [
        {"id": "prep-1", "name": "搅拌"}, {"id": "prep-2", "name": "搅拌"},
        {"id": "cook", "name": "加热", "dependencies": ["prep-1"]}]},
        "claims": [
            {"path": "tasks[0].name", "evidence": [{"start": 0, "end": 2, "quote": "搅拌"}]},
            {"path": "tasks[1].name", "evidence": [{"start": 5, "end": 7, "quote": "搅拌"}]},
        ]}
    predicted = copy.deepcopy(gold_output)
    predicted["recipe"]["tasks"][0]["id"] = "renamed-first"
    predicted["recipe"]["tasks"][1]["id"] = "renamed-second"
    predicted["recipe"]["tasks"][2]["dependencies"] = ["renamed-first"]
    row = {"gold": {"kind": "recipe", "output": gold_output, "route": "direct",
                    "metrics": {"ingredient_entities": [], "quantity_units": [], "durations": [],
                                "critical_edges": [{"normalized_value": "prep-1->cook"}]}},
           "source_text": "自编测试", "raw_recipe": empty, "final_recipe": None,
           "raw_object": predicted, "route": "direct"}
    counts = _layer_counts([row], "raw")
    assert counts["critical_missed_edges"] == _rate(0, 1)


def test_loopback_runner_timeout_usage_and_raw_content_via_in_memory_transport():
    config = BaselineConfig(model="qa-model", model_revision="qa-revision", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"model": "qa-model", "choices": [{"message": {
            "content": "{bad"}, "finish_reason": "stop"}], "usage": {
                "prompt_tokens": 11, "completion_tokens": 3, "reasoning_content": "discard"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    runner = OpenAICompatibleRunner(config, client)
    row = evaluate_one(gold_recipe(), PAIR["source_text"], "direct", runner)
    assert requests[0]["model"] == "qa-model" and requests[0]["seed"] == 1
    assert row["raw_content"] == "{bad" and row["usage"] == {
        "prompt_tokens": 11, "completion_tokens": 3}
    assert row["response_model"] == "qa-model" and row["finish_reason"] == "stop"
    client.close()


def test_local_runner_timeout_keeps_case_and_empty_usage():
    config = BaselineConfig(model="qa-model", model_revision="qa-revision", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")

    def timeout(_request):
        raise httpx.ReadTimeout("synthetic local timeout")

    client = httpx.Client(transport=httpx.MockTransport(timeout))
    row = evaluate_one(gold_recipe(), PAIR["source_text"], "direct",
                       OpenAICompatibleRunner(config, client))
    assert row["runner_error"] == "timeout"
    assert row["raw_content"] is None and row["usage"] is None
    assert row["final_result"]["error_code"] == "timeout"
    assert isinstance(row["latency_ms"], float)
    assert summarize([row], dataset_version="self-authored", config={})["overall"][
        "raw"]["json_parseability"]["denominator"] == 1
    client.close()


def test_successful_call_without_usage_is_counted_as_missing_tokens():
    gold = gold_recipe()
    row = evaluate_one(gold, PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps(PAIR["direct"], ensure_ascii=False),
        "response_model": "qa-model", "latency_ms": 1.5})
    report = summarize([row], dataset_version="self-authored", config={})
    assert row["usage"] is None
    assert (row["error_class"] == "usage_missing" or
            report["overall"].get("usage_missing_requests") == 1)


def test_baseline_gold_gate_prevents_local_call(tmp_path, monkeypatch):
    database = tmp_path / "candidate.sqlite"
    database.write_bytes(b"")
    config = BaselineConfig(model="qa-model", model_revision="qa-revision", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    monkeypatch.setattr(evaluation_module.httpx, "post", lambda *_args, **_kwargs: (
        pytest.fail("baseline called HTTP before Gold gate")))
    with pytest.raises(ValueError, match="frozen gold manifest is absent"):
        run_baseline(database, tmp_path / "missing-gold", config, tmp_path / "out", "qa-v1")
    assert not (tmp_path / "out").exists()


def test_cli_missing_gold_fails_without_output_directory(tmp_path):
    database = tmp_path / "candidate.sqlite"
    database.write_bytes(b"")
    script = Path(__file__).resolve().parents[2] / "scripts/evaluate_baseline.py"
    output = tmp_path / "output"
    result = subprocess.run([
        sys.executable, str(script), "--database", str(database), "--gold-dir",
        str(tmp_path / "missing-gold"), "--output-root", str(output), "--version", "qa-v1",
    ], capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert "T10 frozen gold manifest is absent" in result.stderr
    assert not output.exists()


def test_name_only_base_route_does_not_receive_gold_raw_source(tmp_path, monkeypatch):
    """Bypass only absent real Gold size; inspect run_baseline's actual prompt wiring."""
    path = Path(__file__).resolve().parents[1] / "test_gold_review.py"
    spec = importlib.util.spec_from_file_location("t12_qa_format_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    database, _, _, _, record = module.fixture(tmp_path)
    request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"})
    record["request"] = request.model_dump(mode="json")
    record["request_sha256"] = _request_hash(request)
    gold = {key: record[key] for key in (
        "request", "request_sha256", "source", "strata", "challenge_tags", "final")}
    monkeypatch.setattr(evaluation_module, "_gold_snapshot", lambda *_: (
        [gold], [], {"version": "synthetic-only"}, "a" * 64))
    observed = []

    def capture(chat, _route, _case_id):
        observed.append(json.loads(chat[1]["content"]))
        return refusal("insufficient_information", "source_not_found")

    config = BaselineConfig(model="qa-model", model_revision="qa-revision", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    result = run_baseline(database, tmp_path / "synthetic-gold", config, tmp_path / "out", "qa-v1",
                          runner_factory=lambda _config: contextlib.nullcontext(capture))
    assert result["case_count"] == 1 and len(observed) == 2
    assert result["config"]["input_policy"] == "request_only_base"
    assert all(payload["mode"] == "retrieve_by_name" for payload in observed)
    assert all(payload["source_text"] is None for payload in observed)
    direct = json.loads((tmp_path / "out/qa-v1/direct.jsonl").read_text().strip())
    layered = json.loads((tmp_path / "out/qa-v1/layered.jsonl").read_text().strip())
    assert direct["request_id"] == layered["request_id"]
    assert direct["source_text"] is None and layered["source_text"] is None
    assert direct["input_policy"] == layered["input_policy"] == "request_only_base"
    assert "_gold_source_text" not in direct and "_gold_source_text" not in layered
    assert direct["gold"]["kind"] == "recipe"
    direct_report = json.loads((tmp_path / "out/qa-v1/direct-report.json").read_text())
    assert direct_report["overall"]["population"]["N"] == 1
    assert direct_report["overall"]["population"]["E"] == 1
    assert direct_report["overall"]["final"]["ingredient_entities"]["fn"] == 2


def test_given_source_diagnostic_is_distinct_from_cli_base_policy():
    gold = gold_recipe()
    gold["request"] = {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"}
    observed = []

    def runner(chat, *_):
        observed.append(json.loads(chat[1]["content"]))
        return refusal("insufficient_information", "source_not_found")

    diagnostic = paired_evaluate([gold], [PAIR["source_text"]], runner,
                                 dataset_version="synthetic-only",
                                 config={"input_policy": "given_source_diagnostic"},
                                 input_policy="given_source_diagnostic")
    assert all(payload["source_text"] == PAIR["source_text"] for payload in observed)
    assert all(row["input_policy"] == "given_source_diagnostic"
               for rows in diagnostic["rows"].values() for row in rows)
    assert diagnostic["reports"]["direct"]["overall"]["population"]["N"] == 1
    config = BaselineConfig(model="qa-model", model_revision="qa-revision", seed=1,
                            endpoint="http://127.0.0.1:9999/v1")
    with pytest.raises(ValueError, match="loopback"):
        BaselineConfig.model_validate({**config.model_dump(),
                                       "input_policy": "given_source_diagnostic"})
