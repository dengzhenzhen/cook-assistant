"""Independent T01 envelope checks against the DEV commit."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from recipe_distillation.contract import ErrorCode, ResultStatus, TaskRequest, TaskResult

CASES = Path(__file__).parents[2] / "examples" / "t01_cases.jsonl"
EXAMPLES = {case["case"]: case for case in map(json.loads, CASES.read_text().splitlines())}
VALID_RECIPE = EXAMPLES["complete_text"]["expected"]["recipe"]


@pytest.mark.parametrize(
    "mode,field,other",
    [
        ("extract_text", "text", "dish_name"),
        ("retrieve_by_name", "dish_name", "text"),
    ],
)
def test_request_accepts_only_one_nonblank_mode_field(mode, field, other):
    assert TaskRequest.model_validate({"mode": mode, field: "菜谱"}).mode == mode
    for value in (None, "", " \n "):
        with pytest.raises(ValidationError):
            TaskRequest.model_validate({"mode": mode, field: value})
    with pytest.raises(ValidationError):
        TaskRequest.model_validate({"mode": mode, field: "菜谱", other: "额外资料"})


@pytest.mark.parametrize("payload", [
    {"mode": "extract_text", "text": "菜谱", "image": "base64"},
    {"mode": "extract_text", "text": "菜谱", "contract_version": "2.0"},
    {"mode": "extract_text", "text": "菜" * 20001},
    {"mode": "retrieve_by_name", "dish_name": "菜" * 81},
    {"mode": "ocr", "text": "菜谱"},
])
def test_request_rejects_unversioned_or_out_of_scope_input(payload):
    with pytest.raises(ValidationError):
        TaskRequest.model_validate(payload)


@pytest.mark.parametrize("status", list(ResultStatus))
@pytest.mark.parametrize("code", [None, *ErrorCode])
def test_non_success_status_code_matrix(status, code):
    allowed = {
        ResultStatus.INSUFFICIENT: {
            ErrorCode.SOURCE_NOT_FOUND, ErrorCode.INCOMPLETE_SOURCE, ErrorCode.NOT_A_RECIPE,
        },
        ResultStatus.NEEDS_REVIEW: {
            ErrorCode.MULTIPLE_RECIPES, ErrorCode.AMBIGUOUS_SOURCE, ErrorCode.VALIDATION_FAILED,
        },
        ResultStatus.FAILED: {
            ErrorCode.UNSUPPORTED_CONTENT, ErrorCode.INFERENCE_FAILED, ErrorCode.TIMEOUT,
        },
    }
    payload = {"status": status, "error_code": code}
    if code in allowed.get(status, set()):
        assert TaskResult.model_validate(payload).recipe is None
    else:
        with pytest.raises(ValidationError):
            TaskResult.model_validate(payload)


@pytest.mark.parametrize("source_type", ["manual", "image"])
def test_success_rejects_sources_outside_text_scope(source_type):
    with pytest.raises(ValidationError):
        TaskResult.model_validate({"status": "success", "recipe": {**VALID_RECIPE, "source_type": source_type}})


def test_success_requires_recipe_and_non_success_forbids_it():
    with pytest.raises(ValidationError):
        TaskResult.model_validate({"status": "success"})
    with pytest.raises(ValidationError):
        TaskResult.model_validate({
            "status": "insufficient_information", "error_code": "incomplete_source", "recipe": VALID_RECIPE,
        })


def test_success_cannot_present_implicit_servings_as_source_fact():
    recipe = {key: value for key, value in VALID_RECIPE.items() if key != "servings"}
    result = TaskResult.model_validate({"status": "success", "recipe": recipe})
    serialized = result.model_dump(mode="json")["recipe"]
    assert serialized["servings"] == 2
    assert "recipe.servings" in result.program_default_fields


def test_nested_defaults_are_marked_but_explicit_fields_are_not():
    recipe = {**VALID_RECIPE, "ingredients": [{"name": "鸡蛋", "quantity": "2", "unit": "个"}]}
    result = TaskResult.model_validate({"status": "success", "recipe": recipe})
    paths = result.program_default_fields
    assert paths == sorted(set(paths))
    assert "recipe.servings" in paths
    assert "recipe.ingredients[0].role" in paths
    assert "recipe.ingredients[0].scaling" in paths
    assert "recipe.ingredients[0].scaling.mode" in paths
    assert "recipe.tasks[0].attention_type" in paths
    assert "recipe.tasks[0].duration_seconds" not in paths
    assert "recipe.ingredients[0].quantity" not in paths


def test_preconstructed_recipe_retains_implicit_default_markers():
    from service.schemas import Recipe

    recipe = Recipe.model_validate(VALID_RECIPE)
    result = TaskResult.model_validate({"status": "success", "recipe": recipe})
    assert "recipe.servings" in result.program_default_fields
    assert "recipe.tasks[0].attention_type" in result.program_default_fields


def test_default_markers_survive_json_roundtrip():
    first = TaskResult.model_validate({"status": "success", "recipe": VALID_RECIPE})
    assert "recipe.servings" in first.program_default_fields
    reloaded = TaskResult.model_validate_json(first.model_dump_json())
    assert reloaded.program_default_fields == first.program_default_fields


def test_supplied_default_markers_cannot_override_computed_paths():
    with pytest.raises(ValidationError):
        TaskResult.model_validate({
            "status": "success", "recipe": VALID_RECIPE,
            "program_default_fields": ["recipe.duration_seconds", "recipe.name"],
        })
    with pytest.raises(ValidationError):
        TaskResult.model_validate({
            "status": "success", "recipe": VALID_RECIPE,
            "program_default_fields": [],
        })
    with pytest.raises(ValidationError):
        TaskResult.model_validate({
            "status": "success", "recipe": VALID_RECIPE,
            "program_default_fields": ["recipe.servings", "recipe.servings"],
        })
