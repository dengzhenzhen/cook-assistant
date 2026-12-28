import copy
import json

import pytest

from recipe_distillation.app_teacher import capture_app_text
from recipe_distillation.app_teacher_feasibility import app_feasibility
from test_app_teacher import record


@pytest.fixture
def sheet():
    capture = capture_app_text(record())
    return {"receipt_sha256": "a" * 64, "capture_sha256": "b" * 64,
            "raw_answer": capture["raw_answer_content"], "canonical_answer": capture["training_projection"]}


def test_schedule_is_repeatable_and_not_an_approval(sheet):
    original = copy.deepcopy(sheet)
    report = app_feasibility(sheet)
    assert report == app_feasibility(sheet)
    assert report["raw"] == report["projection"] == {"status": "feasible"}
    assert not report["training_eligible"] and not report["gold_eligible"]
    assert sheet == original
    reduced = app_feasibility(sheet, {"burner": 1})
    assert reduced["raw"] == reduced["projection"] == {"status": "insufficient_resources", "resource": "wok"}


def test_oven_and_invalid_vs_insufficient_capacity(sheet):
    sheet["canonical_answer"]["tasks"][1]["resources"] = {"oven": 1}
    sheet["raw_answer"] = json.dumps(sheet["canonical_answer"])
    assert app_feasibility(sheet)["projection"] == {"status": "insufficient_resources", "resource": "oven"}
    assert app_feasibility(sheet, {"oven": 1})["raw"]["status"] == "feasible"
    sheet["canonical_answer"]["tasks"][1]["resources"] = {"fake": 1}
    assert app_feasibility(sheet)["projection"]["status"] == "invalid_recipe"
    sheet["raw_answer"] = "{}"
    assert app_feasibility(sheet)["raw"]["status"] == "invalid_recipe"


@pytest.mark.parametrize("capacities", [{"oven": True}, {"oven": -1}, {"oven": 101}, {"fake": 1}, []])
def test_invalid_kitchen_rejected(sheet, capacities):
    with pytest.raises(ValueError):
        app_feasibility(sheet, capacities)


def test_name_only_is_not_scheduled(sheet):
    sheet["canonical_answer"] = {"name_only": True, "name": "炒鸡蛋"}
    sheet["raw_answer"] = json.dumps(sheet["canonical_answer"])
    report = app_feasibility(sheet)
    assert report["raw"] == report["projection"] == {"status": "name_only_requires_search"}
