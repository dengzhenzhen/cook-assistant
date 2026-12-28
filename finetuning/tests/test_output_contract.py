import copy
import json
from pathlib import Path

import pytest

from recipe_distillation import TaskRequest, TaskResult
from recipe_distillation.output_contract import (
    DirectOutput,
    InsufficientSource,
    LayeredOutput,
    _evidence_clauses,
    convert_direct,
    convert_layered,
)

EXAMPLES = Path(__file__).parents[1] / "examples" / "t07_pair.json"
SCHEMAS = Path(__file__).parents[1] / "schemas"


def pair():
    return json.loads(EXAMPLES.read_text())


def span(text, quote):
    start = text.index(quote)
    return {"start": start, "end": start + len(quote), "quote": quote}


def reanchor_evidence(value, text, old, new):
    if isinstance(value, dict):
        if {"start", "end", "quote"} <= value.keys():
            return span(text, value["quote"].replace(old, new))
        return {key: reanchor_evidence(item, text, old, new) for key, item in value.items()}
    if isinstance(value, list):
        return [reanchor_evidence(item, text, old, new) for item in value]
    return value


def test_direct_and_layered_pair_make_same_valid_recipe():
    case = pair()
    direct = convert_direct(case["source_text"], DirectOutput.model_validate(case["direct"]))
    layered = convert_layered(case["source_text"], LayeredOutput.model_validate(case["layered"]))
    assert direct.model_dump(mode="json") == layered.model_dump(mode="json") == case["expected_recipe"]
    assert direct.ingredients[0].amount.value == "2"
    assert direct.ingredients[0].amount.unit == "个"
    assert set(direct.tasks[2].dependencies) == {direct.tasks[0].id, direct.tasks[1].id}
    assert convert_layered(case["source_text"], LayeredOutput.model_validate(case["layered"])).recipe_id == layered.recipe_id


def test_only_name_without_source_is_insufficient_not_invented_recipe():
    case = json.loads((EXAMPLES.parent / "t07_name_only.json").read_text())
    request = TaskRequest.model_validate(case["request"])
    result = TaskResult.model_validate(case["expected"])
    assert request.text is None
    assert result.recipe is None


def test_explicit_claim_must_support_asserted_value_not_just_quote():
    case = pair()
    direct = copy.deepcopy(case["direct"])
    direct["claims"][0]["evidence"] = [span(case["source_text"], "鸡蛋2个")]
    with pytest.raises(ValueError, match="asserted value"):
        convert_direct(case["source_text"], DirectOutput.model_validate(direct))
    layered = copy.deepcopy(case["layered"])
    layered["steps"][2]["duration_seconds"] = 60
    with pytest.raises(ValueError, match="duration.*supported"):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))


@pytest.mark.parametrize("replacement", ["翻炒1~2分钟", "翻炒1分钟至2分钟", "翻炒1–2 分钟"])
def test_duration_ranges_cannot_support_exact_endpoint(replacement):
    case = pair()
    text = case["source_text"].replace("翻炒2分钟", replacement)
    for route, model, convert in (
        ("direct", DirectOutput, convert_direct),
        ("layered", LayeredOutput, convert_layered),
    ):
        output = reanchor_evidence(case[route], text, "翻炒2分钟", replacement)
        with pytest.raises(ValueError, match="duration is not supported"):
            convert(text, model.model_validate(output))


def test_evidence_offset_must_match_original_text():
    case = pair()
    layered = copy.deepcopy(case["layered"])
    layered["name_evidence"][0]["start"] += 1
    with pytest.raises(ValueError, match="span"):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))


def test_missing_duration_requires_confirmation_estimate_is_marked():
    case = pair()
    layered = copy.deepcopy(case["layered"])
    step = layered["steps"][2]
    step.update(duration_state="missing", duration_seconds=None, duration_evidence=[])
    with pytest.raises(InsufficientSource):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))
    step.update(duration_state="estimated", duration_seconds=120, estimate_reason="fixture estimate")
    recipe = convert_layered(case["source_text"], LayeredOutput.model_validate(layered))
    assert "tasks[2].duration_seconds" in recipe.estimated_fields
    assert "估计" in recipe.tasks[2].notes


def test_missing_and_unknown_quantity_are_distinct():
    case = pair()
    layered = copy.deepcopy(case["layered"])
    item = layered["ingredients"][0]
    item.update(quantity_state="missing", quantity_raw=None, quantity_evidence=[], unit="")
    recipe = convert_layered(case["source_text"], LayeredOutput.model_validate(layered))
    assert recipe.ingredients[0].quantity == ""
    assert recipe.ingredients[0].amount.kind == "unknown"
    item.update(quantity_state="unknown", quantity_raw="适量",
                quantity_evidence=[span(case["source_text"], "鸡蛋2个")])
    with pytest.raises(ValueError, match="unknown quantity"):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))


def test_unknown_reference_and_cycle_are_rejected():
    case = pair()
    layered = copy.deepcopy(case["layered"])
    layered["steps"][2]["dependencies"][0]["before"] = "not-a-step"
    with pytest.raises(ValueError, match="unknown dependency"):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))
    layered = copy.deepcopy(case["layered"])
    layered["steps"][0]["dependencies"] = [
        {"before": "fry", "evidence": [span(case["source_text"], "切好番茄、打好鸡蛋后")]}
    ]
    with pytest.raises(ValueError, match="cyclic"):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))


def test_adjacent_steps_are_not_automatically_continuous():
    case = pair()
    layered = copy.deepcopy(case["layered"])
    layered["continuous_groups"] = [{
        "task_ids": ["cut", "fry"], "max_gap_seconds": 0,
        "evidence": [span(case["source_text"], "切好番茄、打好鸡蛋后")],
    }]
    with pytest.raises(ValueError, match="continuity"):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))
    layered["continuous_groups"][0]["evidence"] = [span(case["source_text"], "立即")]
    recipe = convert_layered(case["source_text"], LayeredOutput.model_validate(layered))
    assert recipe.continuous_groups[0].max_gap_seconds == 0


def test_hold_cannot_double_count_task_resource():
    case = pair()
    layered = copy.deepcopy(case["layered"])
    layered["holds"] = [{
        "resource_alias": "炒锅", "start_task": "cut", "end_task": "fry",
        "evidence": [span(case["source_text"], "后，立即用炒锅")],
    }]
    with pytest.raises(ValueError, match="both task demand and hold"):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))


def test_layered_servings_accept_explicit_people_count():
    case = pair()
    text = case["source_text"] + "\n一份正好够 2 个人吃。"
    layered = copy.deepcopy(case["layered"])
    layered.update(servings=2, servings_state="explicit",
                   servings_evidence=[span(text, "一份正好够 2 个人吃。")])
    assert convert_layered(text, LayeredOutput.model_validate(layered)).servings == 2


def test_missing_servings_remain_program_default_in_result_envelope():
    case = pair()
    layered = copy.deepcopy(case["layered"])
    layered.update(servings=None, servings_state="missing", servings_evidence=[])
    recipe = convert_layered(case["source_text"], LayeredOutput.model_validate(layered))
    result = TaskResult(status="success", recipe=recipe)
    assert recipe.servings == 2
    assert "recipe.servings" in result.program_default_fields


def test_direct_rejects_image_source_and_unsupported_servings_evidence():
    case = pair()
    direct = copy.deepcopy(case["direct"])
    direct["recipe"]["source_type"] = "image"
    with pytest.raises(ValueError, match="text routes"):
        convert_direct(case["source_text"], DirectOutput.model_validate(direct))
    direct["recipe"]["source_type"] = "text"
    direct["claims"][1]["evidence"] = [span(case["source_text"], "鸡蛋2个")]
    with pytest.raises(ValueError, match="servings"):
        convert_direct(case["source_text"], DirectOutput.model_validate(direct))


def test_number_substring_does_not_support_ingredient_quantity_in_either_route():
    case = pair()
    text = case["source_text"].replace("鸡蛋2个", "鸡蛋12个")
    direct = reanchor_evidence(case["direct"], text, "鸡蛋2个", "鸡蛋12个")
    layered = reanchor_evidence(case["layered"], text, "鸡蛋2个", "鸡蛋12个")
    with pytest.raises(ValueError, match="quantity"):
        convert_direct(text, DirectOutput.model_validate(direct))
    with pytest.raises(ValueError, match="quantity"):
        convert_layered(text, LayeredOutput.model_validate(layered))


def test_duration_number_does_not_support_two_woks_in_either_route():
    case = pair()
    direct = copy.deepcopy(case["direct"])
    layered = copy.deepcopy(case["layered"])
    direct["recipe"]["tasks"][2]["resources"]["wok"] = 2
    layered["steps"][2]["resources"][0]["quantity"] = 2
    with pytest.raises(ValueError, match="resource"):
        convert_direct(case["source_text"], DirectOutput.model_validate(direct))
    with pytest.raises(ValueError, match="resource"):
        convert_layered(case["source_text"], LayeredOutput.model_validate(layered))


def test_explicit_two_woks_are_supported_when_count_attaches_to_resource():
    case = pair()
    text = case["source_text"].replace("用炒锅", "用2口炒锅")
    direct = reanchor_evidence(case["direct"], text, "用炒锅", "用2口炒锅")
    layered = reanchor_evidence(case["layered"], text, "用炒锅", "用2口炒锅")
    direct["recipe"]["tasks"][2]["resources"]["wok"] = 2
    layered["steps"][2]["resources"][0]["quantity"] = 2
    assert convert_direct(text, DirectOutput.model_validate(direct)).tasks[2].resources["wok"] == 2
    assert convert_layered(text, LayeredOutput.model_validate(layered)).tasks[2].resources["wok"] == 2


@pytest.mark.parametrize("separator", ["。", "！", "!", "？", "?", "；", ";", "，", ",", "\n", "\u2028", "\u2029", "\u0085"])
def test_equipment_inventory_in_other_sentence_is_not_step_demand(separator):
    case = pair()
    text = "另备2口炒锅" + separator + case["source_text"]
    direct = reanchor_evidence(case["direct"], text, "", "")
    layered = reanchor_evidence(case["layered"], text, "", "")
    direct["recipe"]["tasks"][2]["resources"]["wok"] = 2
    resource_claim = next(claim for claim in direct["claims"] if claim["path"] == "tasks[2].resources.wok")
    resource_claim["evidence"] = [span(text, text)]
    layered["steps"][2]["resources"][0]["quantity"] = 2
    layered["steps"][2]["resources"][0]["evidence"] = [span(text, text)]
    with pytest.raises(ValueError, match="resource"):
        convert_direct(text, DirectOutput.model_validate(direct))
    with pytest.raises(ValueError, match="resource"):
        convert_layered(text, LayeredOutput.model_validate(layered))


def test_clause_split_preserves_decimal_number():
    assert list(_evidence_clauses("翻炒2.5分钟！另备3口炒锅")) == ["翻炒2.5分钟", "另备3口炒锅"]


@pytest.mark.parametrize("separator", [":", "："])
def test_colon_between_ingredient_and_quantity_is_not_sentence_break(separator):
    case = pair()
    old = "鸡蛋2个"
    new = f"鸡蛋{separator}2个"
    text = case["source_text"].replace(old, new)
    direct = reanchor_evidence(case["direct"], text, old, new)
    layered = reanchor_evidence(case["layered"], text, old, new)
    assert convert_direct(text, DirectOutput.model_validate(direct)).ingredients[0].quantity == "2"
    assert convert_layered(text, LayeredOutput.model_validate(layered)).ingredients[0].quantity == "2"


@pytest.mark.parametrize("quantity,kind", [("1/2", "exact"), ("2-3", "range"), ("2.5", "exact")])
def test_supported_fraction_range_and_decimal_quantities(quantity, kind):
    case = pair()
    old = "鸡蛋2个"
    new = f"鸡蛋：{quantity}个"
    text = case["source_text"].replace(old, new)
    direct = reanchor_evidence(case["direct"], text, old, new)
    layered = reanchor_evidence(case["layered"], text, old, new)
    direct["recipe"]["ingredients"][0]["quantity"] = quantity
    layered["ingredients"][0]["quantity_raw"] = quantity
    result_a = convert_direct(text, DirectOutput.model_validate(direct))
    result_b = convert_layered(text, LayeredOutput.model_validate(layered))
    assert result_a.ingredients[0].amount.kind == kind
    assert result_b.ingredients[0].amount.kind == kind


def _ingredient_range_case(source_amount, quantity, unit="ml", *,
                           source_name="橄榄油", claimed_name=None, quantity_quote=None,
                           amount_before_name=False):
    case = pair()
    old = "鸡蛋2个"
    citation = (f"{source_amount}{source_name}" if amount_before_name else
                f"{source_name}{source_amount}")
    text = case["source_text"].replace(old, citation)
    direct = reanchor_evidence(case["direct"], text, old, citation)
    layered = reanchor_evidence(case["layered"], text, old, citation)
    name = claimed_name or source_name
    direct["recipe"]["ingredients"][0].update(name=name, quantity=quantity, unit=unit)
    layered["ingredients"][0].update(name=name, quantity_raw=quantity, unit=unit)
    if quantity_quote:
        claim = next(item for item in direct["claims"] if item["path"] == "ingredients[0].quantity")
        claim["evidence"] = [span(text, quantity_quote)]
        layered["ingredients"][0]["quantity_evidence"] = [span(text, quantity_quote)]
    return text, direct, layered


@pytest.mark.parametrize("source_amount,unit", [
    ("10ml–15ml", "ml"), ("10 ml ~ 15 ml", "ml"),
    ("10毫升至15毫升", "毫升"), ("10ml–15毫升", "ml"),
    ("10–15ml", "ml"),
])
def test_same_unit_full_range_supports_both_routes(source_amount, unit):
    text, direct, layered = _ingredient_range_case(source_amount, "10-15", unit)
    result_a = convert_direct(text, DirectOutput.model_validate(direct))
    result_b = convert_layered(text, LayeredOutput.model_validate(layered))
    for recipe in (result_a, result_b):
        amount = recipe.ingredients[0].amount
        assert (amount.kind, amount.value, amount.upper, amount.unit) == (
            "range", "10", "15", "ml")


@pytest.mark.parametrize("source_name,before", [
    ("橄榄油", True), ("加入橄榄油", False),
])
def test_range_can_precede_ingredient_or_follow_cooking_verb(source_name, before):
    text, direct, layered = _ingredient_range_case(
        "10ml–15ml", "10-15", source_name=source_name,
        claimed_name="橄榄油", amount_before_name=before,
    )
    assert convert_direct(text, DirectOutput.model_validate(direct)).ingredients[0].amount.kind == "range"
    assert convert_layered(text, LayeredOutput.model_validate(layered)).ingredients[0].amount.kind == "range"


def test_separate_scalar_amount_for_same_ingredient_remains_source_supported():
    text, direct, layered = _ingredient_range_case(
        "5ml", "5", source_name="橄榄油10ml–15ml，另加橄榄油",
        claimed_name="橄榄油", quantity_quote="橄榄油5ml",
    )
    assert convert_direct(text, DirectOutput.model_validate(direct)).ingredients[0].amount.value == "5"
    assert convert_layered(text, LayeredOutput.model_validate(layered)).ingredients[0].amount.value == "5"


def test_range_does_not_accept_suffix_of_a_longer_ingredient_name():
    text, direct, layered = _ingredient_range_case(
        "10ml–15ml", "10-15", source_name="食用橄榄油", claimed_name="橄榄油",
    )
    for model, convert, output in ((DirectOutput, convert_direct, direct),
                                   (LayeredOutput, convert_layered, layered)):
        with pytest.raises(ValueError, match="quantity"):
            convert(text, model.model_validate(output))


@pytest.mark.parametrize("source_amount,quantity,unit,claimed_name,quote,before", [
    ("10ml–15g", "10-15", "ml", None, None, False),
    ("10ml–15ml", "10-20", "ml", None, None, False),
    ("10ml–15ml", "10-15", "ml", "油", None, False),
    ("10ml–15ml", "10-15", "ml", None, "橄榄油10ml", False),
    ("10ml–15ml", "10", "ml", None, "橄榄油10ml", False),
    ("10ml–15ml", "15", "ml", None, "15ml橄榄油", True),
    ("约10ml", "10", "ml", None, "10ml橄榄油", True),
    ("10ml左右", "10", "ml", None, "橄榄油10ml", False),
    ("约10ml–15ml", "10-15", "ml", None, None, True),
    ("10ml–15ml左右", "10-15", "ml", None, None, False),
])
def test_range_endpoints_approximation_mixed_units_and_name_aliases_are_rejected(
    source_amount, quantity, unit, claimed_name, quote, before,
):
    text, direct, layered = _ingredient_range_case(
        source_amount, quantity, unit, claimed_name=claimed_name,
        quantity_quote=quote, amount_before_name=before,
    )
    for model, convert, output in ((DirectOutput, convert_direct, direct),
                                   (LayeredOutput, convert_layered, layered)):
        with pytest.raises(ValueError, match="quantity"):
            convert(text, model.model_validate(output))


@pytest.mark.parametrize("name,model", [("direct-v1", DirectOutput), ("layered-v1", LayeredOutput)])
def test_checked_in_json_schema_matches_runtime_model(name, model):
    assert json.loads((SCHEMAS / f"{name}.schema.json").read_text()) == model.model_json_schema()
