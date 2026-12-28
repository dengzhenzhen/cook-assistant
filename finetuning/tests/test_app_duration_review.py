import pytest

from recipe_distillation.app_teacher_review import _duration_diagnostics


@pytest.mark.parametrize("marker", ["tasks[0].duration_seconds", "recipe.tasks[0].duration_seconds",
                                    "tasks[boil].duration_seconds", "recipe.tasks[boil].duration_seconds",
                                    "tasks.boil.duration_seconds", "recipe.tasks.boil.duration_seconds"])
def test_estimate_marker_recognizes_index_and_task_id(marker):
    sheet = _sheet(marker)
    assert _duration_diagnostics(sheet)[0]["issue"] == "estimate_note_missing"
    assert sheet["field_reviews"][0]["estimated"]
    sheet["canonical_answer"]["tasks"][0]["notes"] = "估计用时两分钟"
    assert _duration_diagnostics(sheet) == []


def _sheet(*markers):
    return {"canonical_answer": {"tasks": [{"id": "boil", "notes": "煮至熟透"}],
                                 "estimated_fields": list(markers)},
            "field_reviews": [{"field_path": "tasks[0].duration_seconds", "value": 120,
                               "estimated": False, "verdict": None}],
            "source": {"text": "煮 2 分钟"}}


def test_exact_mention_is_only_a_review_hint_and_other_task_marker_does_not_count():
    sheet = _sheet("tasks.fry.duration_seconds")
    check, = _duration_diagnostics(sheet)
    assert check["exact_duration_mentioned_in_source"]
    assert check["issue"] == "verify_source_duration_or_mark_estimate"
    assert sheet["field_reviews"][0]["verdict"] is None
    assert not sheet["field_reviews"][0]["estimated"]
    sheet["verified_materials"] = [{"content": "炒 1-2 分钟"}]
    sheet["canonical_answer"]["tasks"][0]["notes"] = "预估"
    check, = _duration_diagnostics(sheet)
    assert check["issue"] == "estimate_field_missing"
    assert not check["exact_duration_mentioned_in_source"]


def test_name_route_has_no_duration_claims():
    assert _duration_diagnostics({"canonical_answer": {"name_only": True, "name": "米饭"}}) == []


@pytest.mark.parametrize("marker", ["tasks[*].duration_seconds", "tasks[boil].duration_seconds（估计）",
                                    "tasks[boil].duration_seconds.note", "tasks[boil ].duration_seconds",
                                    "tasks[1].duration_seconds", "tasks[01].duration_seconds"])
def test_uncertain_duration_aliases_remain_unmarked(marker):
    sheet = _sheet(marker)
    if marker in {"tasks[1].duration_seconds", "tasks[01].duration_seconds"}:
        sheet["canonical_answer"]["tasks"][0]["id"] = marker.split("[")[1].split("]")[0]
    _duration_diagnostics(sheet)
    assert not sheet["field_reviews"][0]["estimated"]


def test_duplicate_task_alias_is_ambiguous_but_index_still_applies():
    sheet = _sheet("tasks[boil].duration_seconds", "tasks[1].duration_seconds")
    sheet["canonical_answer"]["tasks"].append({"id": "boil"})
    sheet["field_reviews"].append({"field_path": "tasks[1].duration_seconds", "value": 60})
    _duration_diagnostics(sheet)
    assert [field["estimated"] for field in sheet["field_reviews"]] == [False, True]


@pytest.mark.parametrize("task_id", ["123", "a:b"])
def test_app_accepted_dotted_ids_do_not_alias_numeric_indices(task_id):
    import json

    from service.deepseek import parse_result

    task = {"id": task_id, "name": "煮", "duration_seconds": 120}
    assert parse_result(json.dumps({"name": "米饭", "tasks": [task]}), "text").tasks
    sheet = _sheet(f"tasks.{task_id}.duration_seconds")
    sheet["canonical_answer"]["tasks"] = [task]
    _duration_diagnostics(sheet)
    assert sheet["field_reviews"][0]["estimated"]
    sheet["canonical_answer"]["estimated_fields"] = ["tasks[123].duration_seconds"]
    _duration_diagnostics(sheet)
    assert not sheet["field_reviews"][0]["estimated"]
