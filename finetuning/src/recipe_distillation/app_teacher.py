"""Offline capture of the App's text-only DeepSeek response contract.

This does not attest that a provider call or a human review occurred. Only
explicitly licensed, non-user source text may enter this artifact.
"""

import copy
import hashlib
import json
import math
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

import cook_scheduler.models as scheduler_models
import service.deepseek as app_deepseek
import service.schemas as app_schemas
from service.deepseek import SYSTEM, AIError, name_only_result, parse_result

CAPTURE_VERSION = "app-teacher-capture-1"
ALLOWED_RECIPE_FIELDS = {
    "name", "servings", "ingredients", "tasks", "holds", "continuous_groups",
    "max_holding_seconds", "estimated_fields",
}
INGREDIENT_FIELDS = {"name", "quantity", "unit", "role", "scaling"}
SCALING_FIELDS = {"mode", "exponent", "fixed_fraction", "note"}
SCALING_MODES = {"auto", "linear", "power", "affine", "fixed", "manual"}
THINKING_MARKER = re.compile(r"<\s*/?\s*think\s*>|reasoning_content", re.IGNORECASE)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _module_sha(module: object) -> str:
    return hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()


def _same_json_value(left: object, right: object) -> bool:
    # Python considers True == 1, including inside lists and objects.
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _same_json_value(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same_json_value(a, b) for a, b in zip(left, right)
        )
    if isinstance(left, Decimal) and left.is_zero() and right.is_zero():
        return left.is_signed() == right.is_signed()
    return left == right


def _checked_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result and not _same_json_value(result[key], value):
            raise ValueError("conflicting_duplicate_json_key")
        result[key] = value
    return result


def _invalid_constant(_value: str) -> None:
    raise ValueError("non_finite_json_number")


def _exact_finite_float(value: str) -> Decimal:
    if not math.isfinite(float(value)):
        raise ValueError("non_finite_json_number")
    # Avoid collapsing distinct decimal tokens that round to the same float.
    return Decimal(value)


def _validate_ingredients(output: dict) -> None:
    ingredients = output.get("ingredients", [])
    if not isinstance(ingredients, list):
        raise ValueError("app_recipe_validation_failed")
    for ingredient in ingredients:
        if not isinstance(ingredient, dict):
            raise ValueError("app_recipe_validation_failed")
        if not set(ingredient) <= INGREDIENT_FIELDS:
            raise ValueError("ingredient_answer_has_non_app_fields")
        if "scaling" in ingredient:
            scaling = ingredient["scaling"]
            if (not isinstance(scaling, dict) or not set(scaling) <= SCALING_FIELDS or
                    scaling.get("mode", "auto") not in tuple(SCALING_MODES)):
                raise ValueError("ingredient_answer_has_non_app_scaling")


def normalize_app_input(text: str, mode: str) -> str:
    request = app_schemas.TextImport(text=text, mode=mode)
    text = request.text.strip()
    if not text:
        raise ValueError("App text input cannot be blank")
    if request.mode == "retrieve_by_name" and len(text) > 80:
        raise ValueError("App dish name exceeds 80 characters")
    return text


def capture_app_text(record: dict) -> dict:
    """Validate an operator-supplied response and preserve its exact answer text.

    The projection keeps model task IDs and references, canonicalizes each
    task's recipe_id to the App prompt's literal, and normalizes numeric
    ingredient quantities as the App does. Identical duplicate members collapse
    to one in the projection. Conflicting duplicate members are rejected.
    """
    if not isinstance(record, dict):
        raise ValueError("invalid_capture_record")
    source = record.get("source")
    response = record.get("response")
    request_text = record.get("request_text")
    if not isinstance(source, dict) or not isinstance(response, dict):
        raise ValueError("source_and_response_required")
    if not set(source) <= {"source_id", "version", "origin", "license_basis", "url", "text"}:
        raise ValueError("unknown_source_metadata")
    if (source.get("origin") not in {"self_authored", "public_licensed"} or
            not isinstance(source.get("license_basis"), str) or
            not source["license_basis"].strip() or
            not isinstance(source.get("source_id"), str) or
            not source["source_id"].strip() or
            type(source.get("version")) is not int or source["version"] < 1 or
            not isinstance(source.get("text"), str) or not source["text"].strip() or
            not isinstance(request_text, str) or not request_text.strip()):
        raise ValueError("licensed_non_user_text_source_required")
    if source["origin"] == "public_licensed" and (
            not isinstance(source.get("url"), str) or
            not source["url"].startswith(("https://", "http://"))):
        raise ValueError("public_source_url_required")
    mode = record.get("input_mode")
    if (request_text != source["text"] or
            normalize_app_input(request_text, mode) != request_text):
        raise ValueError("offline_capture_requires_exact_source_text_input")
    content = response.get("answer_content")
    if (response.get("finish_reason") != "stop" or
            not isinstance(content, str) or not content.strip()):
        raise ValueError("incomplete_or_empty_teacher_answer")
    if (not isinstance(response.get("model"), str) or not response["model"].strip() or
            THINKING_MARKER.search(content)):
        raise ValueError("invalid_teacher_answer_metadata")
    try:
        json.loads(content, object_pairs_hook=_checked_object,
                   parse_constant=_invalid_constant, parse_float=_exact_finite_float)
        # The App uses the standard JSON decoder after the duplicate check.
        output = json.loads(content)
    except (TypeError, ValueError, InvalidOperation, RecursionError) as error:
        raise ValueError("invalid_teacher_json") from error
    if not isinstance(output, dict):
        raise ValueError("teacher_answer_must_be_object")
    try:
        name = name_only_result(content)
    except AIError as error:
        raise ValueError("invalid_name_only_answer") from error
    if name is not None:
        if set(output) != {"name_only", "name"}:
            raise ValueError("name_only_answer_has_extra_fields")
        if mode == "retrieve_by_name" and name != request_text:
            raise ValueError("name_only_answer_differs_from_request")
        status = "name_only_requires_search"
        projection = {"name_only": True, "name": name}
    else:
        if mode == "retrieve_by_name":
            raise ValueError("name_request_requires_name_only_answer")
        if not set(output) <= ALLOWED_RECIPE_FIELDS:
            raise ValueError("recipe_answer_has_non_app_fields")
        _validate_ingredients(output)
        try:
            parse_result(content, "text")
        except (AIError, AttributeError, RecursionError) as error:
            raise ValueError("app_recipe_validation_failed") from error
        projection = copy.deepcopy(output)
        for ingredient in projection.get("ingredients", []):
            quantity = ingredient.get("quantity", "")
            if isinstance(quantity, (int, float)) and not isinstance(quantity, bool):
                ingredient["quantity"] = str(quantity)
        for task in projection["tasks"]:
            task["recipe_id"] = "recipe"
        status = "validated_recipe_draft"
    return {
        "capture_version": CAPTURE_VERSION,
        "status": status,
        "training_eligible": False,
        "evidence_status": "operator_supplied_unverified",
        "app_system_sha256": _sha(SYSTEM),
        "app_validation_code_sha256": {
            "deepseek": _module_sha(app_deepseek),
            "schemas": _module_sha(app_schemas),
            "scheduler_models": _module_sha(scheduler_models),
        },
        "input_mode": mode,
        "request_text": request_text,
        "request_sha256": _sha(request_text),
        "source": {**source, "text_sha256": _sha(source["text"])},
        "provider_model": response["model"],
        "finish_reason": "stop",
        "raw_answer_content": content,
        "raw_answer_sha256": _sha(content),
        "training_projection": projection,
        "training_projection_sha256": _sha(json.dumps(
            projection, ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
    }
