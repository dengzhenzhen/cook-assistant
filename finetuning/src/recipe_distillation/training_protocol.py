"""T11 versioned chat/response union for positive T07 and negative T01 examples."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .contract import TaskRequest, TaskResult
from .output_contract import DirectOutput, LayeredOutput, convert_direct, convert_layered
from .response_schema import schema_hash, schema_json
from .semantic_validation import validate_candidate

PROTOCOL_VERSION = "t11-response-1.1"
PROMPT_VERSION = "t11-system-v2"
SYSTEM_PROMPT = (Path(__file__).resolve().parents[2] / "prompts/t11-system-v2.txt").read_text(
    encoding="utf-8",
)
SCHEMA_SHA256 = schema_hash(include_non_success=True)
PROMPT_SHA256 = hashlib.sha256((SYSTEM_PROMPT + "\n" + SCHEMA_SHA256).encode()).hexdigest()


def messages(request: dict, source_text: str | None, route: str) -> list[dict]:
    parsed = TaskRequest.model_validate(request)
    if route not in {"direct", "layered"}:
        raise ValueError("unsupported T07 route")
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({
                "mode": parsed.mode.value, "request": parsed.model_dump(mode="json"),
                "source_text": source_text, "route": route,
                "response_schema_json": schema_json(route, include_non_success=True),
            }, ensure_ascii=False, sort_keys=True)}]


def expected_answer(final: dict) -> dict:
    if final["kind"] == "recipe":
        if final["expected_status"] != "success":
            raise ValueError("recipe final requires T01 success semantics")
        return final["output"]
    if final["kind"] != "non_success":
        raise ValueError("unknown final kind")
    result = TaskResult.model_validate({"contract_version": "1.0",
                                        "status": final["expected_status"],
                                        "error_code": final["expected_error_code"],
                                        "message": final["insufficient_reason"]})
    if result.status.value == "success":
        raise ValueError("negative training answer cannot be success")
    return result.model_dump(mode="json")


def validate_answer(source_text: str | None, route: str, answer: dict) -> str:
    """Return response kind after T01 or T07/T09 validation; never repair silently."""
    if route not in {"direct", "layered"}:
        raise ValueError("unsupported T07 route")
    if "contract_version" in answer:
        result = TaskResult.model_validate(answer)
        if result.status.value == "success":
            raise ValueError("success must use T07 output route")
        return "non_success"
    if source_text is None:
        raise ValueError("T07 recipe needs complete source text")
    if route == "direct":
        recipe = convert_direct(source_text, DirectOutput.model_validate(answer))
    else:
        recipe = convert_layered(source_text, LayeredOutput.model_validate(answer))
    envelope = {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
                "training_eligible": False, "route": route,
                "raw_hash": hashlib.sha256(source_text.encode()).hexdigest(),
                "output": answer, "converted_recipe": recipe.model_dump(mode="json")}
    if validate_candidate(source_text, envelope)["status"] == "label_invalid":
        raise ValueError("T09 rejected training answer")
    return "recipe"
