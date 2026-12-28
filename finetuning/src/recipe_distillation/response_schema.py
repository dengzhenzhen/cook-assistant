"""Deterministic wire schemas shared by teacher, student and evaluation prompts."""

import hashlib
import json

from .output_contract import DirectOutput, LayeredOutput


def _compact(value):
    if isinstance(value, dict):
        return {key: _compact(item) for key, item in value.items() if key not in {"title", "default"}}
    if isinstance(value, list):
        return [_compact(item) for item in value]
    return value


def success_schema(route: str) -> dict:
    if route not in {"direct", "layered"}:
        raise ValueError("unsupported T07 route")
    model = DirectOutput if route == "direct" else LayeredOutput
    return _compact(model.model_json_schema())


def non_success_schema() -> dict:
    """Only T01 rejection shapes; success TaskResult is forbidden on this wire."""
    allowed = {"insufficient_information": ["source_not_found", "incomplete_source", "not_a_recipe"],
               "needs_human_review": ["multiple_recipes", "ambiguous_source", "validation_failed"],
               "failed": ["unsupported_content", "inference_failed", "timeout"]}
    return {"oneOf": [{"type": "object", "additionalProperties": False,
                       "properties": {"contract_version": {"const": "1.0"},
                                      "status": {"const": status},
                                      "error_code": {"enum": codes},
                                      "recipe": {"type": "null"},
                                      "message": {"type": "string", "maxLength": 1000},
                                      "program_default_fields": {"type": "array", "maxItems": 0}},
                       "required": ["contract_version", "status", "error_code", "recipe"]}
                      for status, codes in allowed.items()]}


def schema_json(route: str, *, include_non_success: bool) -> str:
    value = {"t07_success": success_schema(route)}
    if include_non_success:
        value["t01_non_success"] = non_success_schema()
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def schema_hash(*, include_non_success: bool) -> str:
    text = "\n".join(schema_json(route, include_non_success=include_non_success)
                     for route in ("direct", "layered"))
    return hashlib.sha256(text.encode()).hexdigest()
