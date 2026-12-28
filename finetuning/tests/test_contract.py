import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from recipe_distillation import TaskRequest, TaskResult

CASES = Path(__file__).parents[1] / "examples" / "t01_cases.jsonl"


@pytest.mark.parametrize("case", [json.loads(line) for line in CASES.read_text().splitlines()], ids=lambda item: item["case"])
def test_five_scope_examples_validate(case):
    request = TaskRequest.model_validate(case["request"])
    expected = TaskResult.model_validate(case["expected"])
    assert request.contract_version == expected.contract_version == "1.0"
    assert expected.model_dump(mode="json")["status"] == case["expected"]["status"]


@pytest.mark.parametrize("payload", [
    {"mode": "extract_text", "text": " "},
    {"mode": "extract_text", "text": "炒菜", "dish_name": "炒菜"},
    {"mode": "retrieve_by_name", "dish_name": " "},
    {"mode": "retrieve_by_name", "dish_name": "炒菜", "text": "正文"},
    {"mode": "image", "text": "recipe"},
    {"contract_version": "2.0", "mode": "extract_text", "text": "炒菜"},
])
def test_rejects_out_of_scope_or_ambiguous_requests(payload):
    with pytest.raises(ValidationError):
        TaskRequest.model_validate(payload)


def test_result_status_requires_matching_code_and_recipe():
    success = json.loads(CASES.read_text().splitlines()[0])["expected"]
    with pytest.raises(ValidationError):
        TaskResult.model_validate({"status": "success"})
    with pytest.raises(ValidationError):
        TaskResult.model_validate({"status": "failed", "error_code": "source_not_found"})
    with pytest.raises(ValidationError):
        TaskResult.model_validate({**success, "error_code": "timeout"})
    with pytest.raises(ValidationError):
        TaskResult.model_validate({**success, "status": "needs_human_review", "error_code": "multiple_recipes"})


def test_rejects_image_recipe_even_if_legacy_schema_allows_it():
    success = json.loads(CASES.read_text().splitlines()[0])["expected"]
    success["recipe"]["source_type"] = "image"
    with pytest.raises(ValidationError):
        TaskResult.model_validate(success)


def test_success_marks_implicit_recipe_and_nested_defaults():
    payload = {"status": "success", "recipe": {
        "recipe_id": "r1", "name": "煮米饭", "source_type": "text",
        "tasks": [{"id": "cook", "recipe_id": "r1", "name": "煮米饭", "duration_seconds": 600}],
    }}
    result = TaskResult.model_validate(payload).model_dump(mode="json")
    assert result["recipe"]["servings"] == 2
    assert "recipe.servings" in result["program_default_fields"]
    assert "recipe.max_holding_seconds" in result["program_default_fields"]
    assert "recipe.tasks[0].resources" in result["program_default_fields"]
    assert "recipe.tasks[0].attention_type" in result["program_default_fields"]
    assert "recipe.tasks[0].duration_seconds" not in result["program_default_fields"]


def test_missing_duration_cannot_be_hidden_by_defaults():
    payload = {"status": "success", "recipe": {
        "recipe_id": "r1", "name": "煮米饭", "source_type": "text",
        "tasks": [{"id": "cook", "recipe_id": "r1", "name": "煮米饭"}],
    }}
    with pytest.raises(ValidationError):
        TaskResult.model_validate(payload)


def test_program_defaults_survive_json_roundtrip():
    payload = {"status": "success", "recipe": {
        "recipe_id": "r1", "name": "煮米饭", "source_type": "text",
        "tasks": [{"id": "cook", "recipe_id": "r1", "name": "煮米饭", "duration_seconds": 600}],
    }}
    first = TaskResult.model_validate(payload)
    second = TaskResult.model_validate_json(first.model_dump_json())
    assert second.program_default_fields == first.program_default_fields
    assert "recipe.servings" in second.program_default_fields


def test_rejects_invalid_or_erased_program_default_paths():
    payload = {"status": "success", "recipe": {
        "recipe_id": "r1", "name": "煮米饭", "source_type": "text",
        "tasks": [{"id": "cook", "recipe_id": "r1", "name": "煮米饭", "duration_seconds": 600}],
    }}
    with pytest.raises(ValidationError):
        TaskResult.model_validate({**payload, "program_default_fields": ["recipe.no_such_field"]})
    with pytest.raises(ValidationError):
        TaskResult.model_validate({**payload, "program_default_fields": []})
