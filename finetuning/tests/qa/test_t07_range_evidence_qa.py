"""Independent T07 quantity range citation matrix for both conversion routes."""

import json
from pathlib import Path

import pytest

from recipe_distillation.output_contract import (
    DirectOutput,
    LayeredOutput,
    convert_direct,
    convert_layered,
)

PAIR = Path(__file__).parents[2] / "examples/t07_pair.json"


def _case(source_amount, claimed_quantity, unit="ml", *, source_name="橄榄油",
          claimed_name="橄榄油", before=False, quote=None):
    pair = json.loads(PAIR.read_text())
    old = "鸡蛋2个"
    replacement = (f"{source_amount}{source_name}" if before else
                   f"{source_name}{source_amount}")
    raw = pair["source_text"].replace(old, replacement)

    def rebase(node):
        if isinstance(node, list):
            return [rebase(item) for item in node]
        if isinstance(node, dict):
            if set(node) == {"start", "end", "quote"}:
                cited = node["quote"].replace(old, replacement)
                start = raw.index(cited)
                return {"start": start, "end": start + len(cited), "quote": cited}
            return {key: rebase(item) for key, item in node.items()}
        return node

    outputs = {route: rebase(pair[route]) for route in ("direct", "layered")}
    outputs["direct"]["recipe"]["ingredients"][0].update(
        name=claimed_name, quantity=claimed_quantity, unit=unit)
    outputs["layered"]["ingredients"][0].update(
        name=claimed_name, quantity_raw=claimed_quantity, unit=unit)
    if quote is not None:
        start = raw.index(quote)
        citation = {"start": start, "end": start + len(quote), "quote": quote}
        claim = next(item for item in outputs["direct"]["claims"] if item["path"] ==
                     "ingredients[0].quantity")
        claim["evidence"] = [citation]
        outputs["layered"]["ingredients"][0]["quantity_evidence"] = [citation]
    return raw, outputs


@pytest.mark.parametrize("source_amount,quantity,unit,before", [
    ("10ml–15ml", "10-15", "ml", False),
    ("10毫升至15ml", "10-15", "ml", False),
    ("10～15毫升", "10-15", "毫升", True),
    ("10ml–15毫升", "10-15", "毫升", True),
])
def test_complete_same_unit_range_accepts_both_routes(source_amount, quantity, unit, before):
    raw, outputs = _case(source_amount, quantity, unit, before=before)
    direct = convert_direct(raw, DirectOutput.model_validate(outputs["direct"]))
    layered = convert_layered(raw, LayeredOutput.model_validate(outputs["layered"]))
    assert direct.model_dump(mode="json") == layered.model_dump(mode="json")
    assert (direct.ingredients[0].amount.kind, direct.ingredients[0].amount.value,
            direct.ingredients[0].amount.upper, direct.ingredients[0].amount.unit) == (
                "range", "10", "15", "ml")


@pytest.mark.parametrize("source_amount,quantity,unit,source_name,claimed_name,before,quote", [
    ("10ml–15g", "10-15", "ml", "橄榄油", "橄榄油", False, None),
    ("10ml–15ml", "10-20", "ml", "橄榄油", "橄榄油", False, None),
    ("10ml–15ml", "10", "ml", "橄榄油", "橄榄油", False, "橄榄油10ml"),
    ("10ml–15ml", "15", "ml", "橄榄油", "橄榄油", True, "15ml橄榄油"),
    ("约10ml–15ml", "10-15", "ml", "橄榄油", "橄榄油", True, None),
    ("10ml–15ml左右", "10-15", "ml", "橄榄油", "橄榄油", False, None),
    ("10ml–15ml", "10-15", "ml", "食用橄榄油", "橄榄油", False, None),
])
def test_range_and_alias_counterexamples_reject_both_routes(
        source_amount, quantity, unit, source_name, claimed_name, before, quote):
    raw, outputs = _case(source_amount, quantity, unit, source_name=source_name,
                         claimed_name=claimed_name, before=before, quote=quote)
    for route, model, convert in (("direct", DirectOutput, convert_direct),
                                  ("layered", LayeredOutput, convert_layered)):
        with pytest.raises(ValueError, match="quantity"):
            convert(raw, model.model_validate(outputs[route]))
