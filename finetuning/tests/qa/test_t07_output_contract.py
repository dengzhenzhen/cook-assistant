"""Independent acceptance checks for the T07 output contract."""

import copy
import json
from pathlib import Path

import pytest

from recipe_distillation.output_contract import (
    DirectOutput,
    LayeredOutput,
    convert_direct,
    convert_layered,
)

PAIR = Path(__file__).parents[2] / "examples" / "t07_pair.json"


def pair():
    return json.loads(PAIR.read_text())


def rebase_spans(value, source, old="鸡蛋2个", new="鸡蛋12个"):
    """Keep every evidence offset valid when changing the source text."""
    if isinstance(value, dict):
        if set(value) == {"start", "end", "quote"}:
            value["quote"] = value["quote"].replace(old, new)
            value["start"] = source.index(value["quote"])
            value["end"] = value["start"] + len(value["quote"])
        else:
            for child in value.values():
                rebase_spans(child, source, old, new)
    elif isinstance(value, list):
        for child in value:
            rebase_spans(child, source, old, new)


@pytest.mark.parametrize("route", ["direct", "layered"])
def test_explicit_quantity_cannot_be_substring_of_larger_source_number(route):
    case = pair()
    source = case["source_text"].replace("鸡蛋2个", "鸡蛋12个")
    output = copy.deepcopy(case[route])
    rebase_spans(output, source)
    model = DirectOutput if route == "direct" else LayeredOutput
    convert = convert_direct if route == "direct" else convert_layered
    with pytest.raises(ValueError, match="quantity.*supported"):
        convert(source, model.model_validate(output))


@pytest.mark.parametrize("route", ["direct", "layered"])
def test_two_woks_cannot_be_justified_by_two_minutes(route):
    case = pair()
    output = copy.deepcopy(case[route])
    if route == "direct":
        output["recipe"]["tasks"][2]["resources"]["wok"] = 2
    else:
        output["steps"][2]["resources"][0]["quantity"] = 2
    model = DirectOutput if route == "direct" else LayeredOutput
    convert = convert_direct if route == "direct" else convert_layered
    with pytest.raises(ValueError, match="resource(?: quantity)? is not supported"):
        convert(case["source_text"], model.model_validate(output))


@pytest.mark.parametrize("route", ["direct", "layered"])
def test_two_woks_with_count_attached_to_task_are_accepted(route):
    case = pair()
    source = case["source_text"].replace("用炒锅", "用2口炒锅")
    output = copy.deepcopy(case[route])
    rebase_spans(output, source, "用炒锅", "用2口炒锅")
    if route == "direct":
        output["recipe"]["tasks"][2]["resources"]["wok"] = 2
    else:
        output["steps"][2]["resources"][0]["quantity"] = 2
    model = DirectOutput if route == "direct" else LayeredOutput
    convert = convert_direct if route == "direct" else convert_layered
    assert convert(source, model.model_validate(output)).tasks[2].resources["wok"] == 2


@pytest.mark.parametrize("route", ["direct", "layered"])
@pytest.mark.parametrize(
    "separator", ["。", ".", "；", ";", "\n", "\u2028", "\u2029", "\u0085", "，", ",", "！", "!", "？", "?"],
)
def test_two_woks_in_other_sentence_do_not_support_frying_resource_count(route, separator):
    case = pair()
    source = case["source_text"].replace("立即用炒锅", f"另备2口炒锅{separator}立即用炒锅")
    output = copy.deepcopy(case[route])
    rebase_spans(output, source, "", "")
    full_evidence = {"start": 0, "end": len(source), "quote": source}
    if route == "direct":
        output["recipe"]["tasks"][2]["resources"]["wok"] = 2
        resource_claim = next(
            claim for claim in output["claims"] if claim["path"] == "tasks[2].resources.wok"
        )
        resource_claim["evidence"] = [full_evidence]
    else:
        output["steps"][2]["resources"][0]["quantity"] = 2
        output["steps"][2]["resources"][0]["evidence"] = [full_evidence]
    model = DirectOutput if route == "direct" else LayeredOutput
    convert = convert_direct if route == "direct" else convert_layered
    with pytest.raises(ValueError, match="resource(?: quantity)? is not supported"):
        convert(source, model.model_validate(output))


def test_decimal_duration_and_two_woks_convert_to_same_recipe_in_both_routes():
    case = pair()
    source = case["source_text"].replace("用炒锅翻炒2分钟", "用2口炒锅翻炒2.5分钟")
    outputs = {}
    for route in ("direct", "layered"):
        output = copy.deepcopy(case[route])
        if route == "direct":
            resource_claim = next(
                claim for claim in output["claims"] if claim["path"] == "tasks[2].resources.wok"
            )
            resource_claim["evidence"][0]["quote"] = resource_claim["evidence"][0]["quote"].replace(
                "用炒锅", "用2口炒锅"
            )
        else:
            resource_evidence = output["steps"][2]["resources"][0]["evidence"][0]
            resource_evidence["quote"] = resource_evidence["quote"].replace("用炒锅", "用2口炒锅")
        rebase_spans(output, source, "翻炒2分钟", "翻炒2.5分钟")
        if route == "direct":
            output["recipe"]["tasks"][2]["duration_seconds"] = 150
            output["recipe"]["tasks"][2]["resources"]["wok"] = 2
            outputs[route] = convert_direct(source, DirectOutput.model_validate(output))
        else:
            output["steps"][2]["duration_seconds"] = 150
            output["steps"][2]["resources"][0]["quantity"] = 2
            outputs[route] = convert_layered(source, LayeredOutput.model_validate(output))
    assert outputs["direct"].model_dump(mode="json") == outputs["layered"].model_dump(mode="json")
    assert outputs["direct"].tasks[2].duration_seconds == 150
    assert outputs["direct"].tasks[2].resources["wok"] == 2


@pytest.mark.parametrize("separator", ["：", ":"])
@pytest.mark.parametrize("route", ["direct", "layered"])
def test_explicit_ingredient_quantity_with_label_separator_is_accepted(separator, route):
    case = pair()
    source = case["source_text"].replace("鸡蛋2个", f"鸡蛋{separator}2个")
    output = copy.deepcopy(case[route])
    rebase_spans(output, source, "鸡蛋2个", f"鸡蛋{separator}2个")
    if route == "direct":
        recipe = convert_direct(source, DirectOutput.model_validate(output))
    else:
        recipe = convert_layered(source, LayeredOutput.model_validate(output))
    assert recipe.ingredients[0].amount.value == "2"


@pytest.mark.parametrize(
    "quantity,kind,value,upper",
    [("1/2", "exact", "0.5", None), ("2-3", "range", "2", "3"),
     ("2.5", "exact", "2.5", None)],
)
def test_fraction_range_decimal_quantity_keep_a_b_recipe_equivalent(quantity, kind, value, upper):
    case = pair()
    source = case["source_text"].replace("鸡蛋2个", f"鸡蛋：{quantity}个")
    recipes = {}
    for route in ("direct", "layered"):
        output = copy.deepcopy(case[route])
        rebase_spans(output, source, "鸡蛋2个", f"鸡蛋：{quantity}个")
        if route == "direct":
            output["recipe"]["ingredients"][0]["quantity"] = quantity
            recipes[route] = convert_direct(source, DirectOutput.model_validate(output))
        else:
            output["ingredients"][0]["quantity_raw"] = quantity
            recipes[route] = convert_layered(source, LayeredOutput.model_validate(output))
    assert recipes["direct"].model_dump(mode="json") == recipes["layered"].model_dump(mode="json")
    amount = recipes["direct"].ingredients[0].amount
    assert (amount.kind, amount.value, amount.upper) == (kind, value, upper)
