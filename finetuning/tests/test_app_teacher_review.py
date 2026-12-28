"""Regression cases for worksheet projection of omitted App defaults."""

from recipe_distillation.app_teacher import _sha
from recipe_distillation.app_teacher_live import _json
from recipe_distillation.app_teacher_review import _claims


def test_worksheet_lists_holds_and_continuous_groups_with_default_fields_omitted():
    canonical = {
        "name": "炒鸡蛋",
        "tasks": [{"id": "first", "name": "热锅"}, {"id": "second", "name": "炒蛋"}],
        "holds": [{"resource": "wok", "start_task": "first"}],
        "continuous_groups": [{"task_ids": ["first", "second"]}],
    }
    before = _json(canonical)
    facts = {fact["field_path"]: fact for fact in _claims(
        {"training_projection": canonical, "status": "validated_recipe_draft"},
    )}
    hold = facts["holds[0]"]
    group = facts["continuous_groups[0]"]
    assert hold["value"] == {"resource": "wok", "start_task": "热锅"}
    assert group["value"] == {"tasks": ["热锅", "炒蛋"]}
    assert hold["omitted_app_default_fields"] == ["end_task", "quantity"]
    assert group["omitted_app_default_fields"] == ["max_gap_seconds"]
    assert hold["value_sha256"] == _sha(_json(hold["value"]))
    assert group["value_sha256"] == _sha(_json(group["value"]))
    assert _json(canonical) == before
