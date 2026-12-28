"""T12 fixed-denominator, paired T07/T01 evaluation without silent repair."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import time
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from service.completion_json import strict_completion_json

from .contract import TaskResult
from .gold_review import FinalReview
from .metrics_provenance import rules_provenance
from .output_contract import DirectOutput, LayeredOutput, convert_direct, convert_layered
from .semantic_validation import validate_candidate
from .split_pack import _gold_snapshot, _record_text, normalized_name
from .training_protocol import messages

EVALUATION_VERSION = "t12-1.0"
UNIT_SCALES = {"克": ("g", Decimal(1)), "g": ("g", Decimal(1)),
               "千克": ("g", Decimal(1000)), "kg": ("g", Decimal(1000)),
               "毫升": ("ml", Decimal(1)), "ml": ("ml", Decimal(1)),
               "升": ("ml", Decimal(1000)), "l": ("ml", Decimal(1000))}
NUMBER_UNIT = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([^\d\s]*)\s*$")
THINK_MARKER = re.compile(r"(?is)<\s*/?\s*think\s*>|\"reasoning_content\"\s*:")


class BaselineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evaluation_version: str = EVALUATION_VERSION
    model: str = Field(min_length=1)
    model_revision: str = Field(min_length=1)
    temperature: float = Field(default=0, ge=0, le=2, allow_inf_nan=False)
    max_tokens: int = Field(default=2048, strict=True, ge=1, le=8192)
    seed: int = Field(strict=True)
    timeout_seconds: float = Field(default=120, gt=0, le=300, allow_inf_nan=False)
    endpoint: str
    input_policy: str = "request_only_base"

    @model_validator(mode="after")
    def local_only(self):
        url = httpx.URL(self.endpoint)
        if (self.evaluation_version != EVALUATION_VERSION or
                self.input_policy != "request_only_base" or url.scheme != "http" or
                url.host not in {"127.0.0.1", "localhost", "::1"} or url.userinfo or
                url.query or url.fragment or url.path.rstrip("/") != "/v1"):
            raise ValueError("T12 baseline needs a versioned loopback OpenAI endpoint")
        return self


class OpenAICompatibleRunner:
    """One terminal local request per case; errors remain in the evaluation denominator."""

    def __init__(self, config: BaselineConfig, client: httpx.Client | None = None):
        self.config = config
        self._owns_client = client is None
        self.client = client or httpx.Client(trust_env=False, follow_redirects=False)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def __call__(self, chat: list[dict], route: str, case_id: str) -> dict:
        del route, case_id
        payload = {"model": self.config.model, "messages": chat,
                   "temperature": self.config.temperature, "max_tokens": self.config.max_tokens,
                   "seed": self.config.seed, "stream": False}
        start = time.monotonic()
        try:
            response = self.client.post(self.config.endpoint.rstrip("/") + "/chat/completions",
                                        json=payload, timeout=self.config.timeout_seconds)
            response.raise_for_status()
            body = strict_completion_json(response.content)
            content = body["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("missing model response content")
            if body.get("model") != self.config.model:
                return {"error": "inference_failed", "error_detail": "response model differs from config",
                        "response_model": body.get("model"),
                        "latency_ms": round((time.monotonic() - start) * 1000, 3)}
            return {"content": content, "response_model": body.get("model"),
                    "usage": body.get("usage"), "finish_reason": body["choices"][0].get("finish_reason"),
                    "latency_ms": round((time.monotonic() - start) * 1000, 3)}
        except httpx.TimeoutException as exc:
            return {"error": "timeout", "error_detail": str(exc)[:300],
                    "latency_ms": round((time.monotonic() - start) * 1000, 3)}
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, RecursionError) as exc:
            return {"error": "inference_failed", "error_detail": str(exc)[:300],
                    "latency_ms": round((time.monotonic() - start) * 1000, 3)}


def _canonical_quantity(value: str) -> tuple[str, str] | str:
    match = NUMBER_UNIT.fullmatch(value)
    if not match:
        return normalized_name(value)
    try:
        number = Decimal(match[1])
    except InvalidOperation:
        return normalized_name(value)
    unit, factor = UNIT_SCALES.get(match[2].lower(), (match[2], Decimal(1)))
    return format((number * factor).normalize(), "f"), unit


def _rate(numerator: int, denominator: int) -> dict:
    if denominator == 0:
        return {"numerator": numerator, "denominator": 0, "value": None,
                "ci95": None, "display": "N/A"}
    p = numerator / denominator
    z = 1.959963984540054
    z2 = z * z
    center = (p + z2 / (2 * denominator)) / (1 + z2 / denominator)
    half = z * math.sqrt(p * (1 - p) / denominator + z2 / (4 * denominator**2)) / (
        1 + z2 / denominator
    )
    return {"numerator": numerator, "denominator": denominator, "value": p,
            "ci95": [max(0.0, center - half), min(1.0, center + half)]}


def _f1(tp: int, fp: int, fn: int) -> dict:
    denominator = 2 * tp + fp + fn
    return {"tp": tp, "fp": fp, "fn": fn,
            "precision": _rate(tp, tp + fp), "recall": _rate(tp, tp + fn),
            "f1": _rate(2 * tp, denominator)}


def _final_failure(code: str, message: str) -> dict:
    if code in {"timeout", "inference_failed"}:
        status = "failed"
    else:
        status = "needs_human_review"
        code = "validation_failed"
    return TaskResult.model_validate({"status": status, "error_code": code,
                                      "message": message[:1000]}).model_dump(mode="json")


def _positive_output(raw: dict, route: str, source_text: str):
    parsed = DirectOutput.model_validate(raw) if route == "direct" else LayeredOutput.model_validate(raw)
    recipe = convert_direct(source_text, parsed) if route == "direct" else convert_layered(source_text, parsed)
    return recipe


def _raw_projection(parsed: DirectOutput | LayeredOutput, route: str) -> dict:
    if route == "direct":
        return parsed.recipe.model_dump(mode="json")
    ingredients = [{"name": item.name, "quantity": item.quantity_raw or "", "unit": item.unit}
                   for item in parsed.ingredients]
    tasks = [{"id": item.local_id, "name": item.name,
              "duration_seconds": item.duration_seconds,
              "resources": {resource.alias: resource.quantity for resource in item.resources},
              "dependencies": [dep.before for dep in item.dependencies]}
             for item in parsed.steps]
    estimated = [f"ingredients[{index}].quantity" for index, item in enumerate(parsed.ingredients)
                 if item.quantity_state.value == "estimated"]
    estimated.extend(f"tasks[{index}].duration_seconds" for index, item in enumerate(parsed.steps)
                     if item.duration_state.value == "estimated")
    return {"ingredients": ingredients, "tasks": tasks, "estimated_fields": estimated}


def _partial_raw_projection(raw: dict, route: str) -> dict | None:
    """Score readable raw fields without making an invalid T07 object schema-valid."""
    payload = raw.get("recipe") if route == "direct" else raw
    if not isinstance(payload, dict):
        return None
    ingredients = []
    for item in payload.get("ingredients", []) if isinstance(payload.get("ingredients"), list) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
            ingredients.append({"name": item["name"],
                                "quantity": (item.get("quantity") if route == "direct" else
                                             item.get("quantity_raw")) if isinstance(
                                                 item.get("quantity" if route == "direct" else "quantity_raw"), str)
                                             else "",
                                "unit": item.get("unit") if isinstance(item.get("unit"), str) else ""})
    tasks = []
    key = "tasks" if route == "direct" else "steps"
    for index, item in enumerate(payload.get(key, []) if isinstance(payload.get(key), list) else []):
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
            continue
        task_id = item.get("id" if route == "direct" else "local_id")
        duration = item.get("duration_seconds")
        resources = item.get("resources")
        if route == "layered" and isinstance(resources, list):
            resources = {entry["alias"]: entry.get("quantity", 1) for entry in resources
                         if isinstance(entry, dict) and isinstance(entry.get("alias"), str)}
        dependencies = item.get("dependencies")
        if route == "layered" and isinstance(dependencies, list):
            dependencies = [entry["before"] for entry in dependencies
                            if isinstance(entry, dict) and isinstance(entry.get("before"), str)]
        tasks.append({"id": task_id if isinstance(task_id, str) else f"raw-{index}",
                      "name": item["name"],
                      "duration_seconds": duration if type(duration) is int and duration > 0 else None,
                      "resources": {k: v for k, v in resources.items() if isinstance(k, str)
                                    and type(v) is int and v > 0} if isinstance(resources, dict) else {},
                      "dependencies": [dep for dep in dependencies if isinstance(dep, str)]
                      if isinstance(dependencies, list) else []})
    estimated = payload.get("estimated_fields")
    if not ingredients and not tasks and not isinstance(payload.get("name"), str):
        return None
    return {"name": payload.get("name") if isinstance(payload.get("name"), str) else None,
            "ingredients": ingredients, "tasks": tasks,
            "estimated_fields": [item for item in estimated if isinstance(item, str)]
            if isinstance(estimated, list) else []}


def evaluate_one(gold: dict, source_text: str | None, route: str,
                 runner: Callable[[list[dict], str, str], dict], *,
                 gold_source_text: str | None = None,
                 input_policy: str = "given_source_diagnostic") -> dict:
    if input_policy not in {"given_source_diagnostic", "request_only_base", "rag_index"}:
        raise ValueError("unknown evaluation input policy")
    scoring_source = gold_source_text if gold_source_text is not None else source_text
    request_id = hashlib.sha256(json.dumps({"request": gold["request_sha256"],
        "source": gold.get("source")}, sort_keys=True).encode()).hexdigest()
    try:
        call = runner(messages(gold["request"], source_text, route), route, request_id)
    except TimeoutError:
        call = {"error": "timeout"}
    except Exception as exc:
        call = {"error": "inference_failed", "error_detail": str(exc)[:300]}
    raw_content = call.get("content")
    error = call.get("error")
    redacted_reasoning_sha256 = None
    if isinstance(raw_content, str) and THINK_MARKER.search(raw_content):
        redacted_reasoning_sha256 = hashlib.sha256(raw_content.encode()).hexdigest()
        raw_content = None
        error = "reasoning_redacted"
    raw_json = None
    raw_parseable = raw_schema_valid = False
    raw_recipe = None
    raw_recipe_converted = False
    final_recipe = None
    final_result = None
    validation_error = None
    error_class = error
    if isinstance(raw_content, str) and error is None:
        try:
            raw_json = strict_completion_json(raw_content)
            raw_parseable = isinstance(raw_json, dict)
        except (ValueError, TypeError, RecursionError):
            validation_error = "invalid_json"
            error_class = "invalid_json"
        if raw_parseable:
            if "contract_version" not in raw_json:
                raw_recipe = _partial_raw_projection(raw_json, route)
            try:
                if "contract_version" in raw_json:
                    result = TaskResult.model_validate(raw_json)
                    if result.status.value == "success":
                        raise ValueError("success must use T07 output")
                    raw_schema_valid = True
                    final_result = result.model_dump(mode="json")
                else:
                    parsed = (DirectOutput if route == "direct" else LayeredOutput).model_validate(raw_json)
                    raw_schema_valid = True
                    raw_recipe = _raw_projection(parsed, route)
                    if source_text is None:
                        raise ValueError("recipe output without source")
                    raw_recipe = _positive_output(raw_json, route, source_text).model_dump(mode="json")
                    raw_recipe_converted = True
                    envelope = {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
                                "training_eligible": False, "route": route,
                                "raw_hash": hashlib.sha256(source_text.encode()).hexdigest(),
                                "output": raw_json,
                                "converted_recipe": raw_recipe}
                    semantic = validate_candidate(source_text, envelope)
                    if semantic["status"] == "semantic_pass":
                        final_recipe = raw_recipe
                        final_result = TaskResult.model_validate({"status": "success",
                            "recipe": raw_recipe}).model_dump(mode="json")
                    else:
                        validation_error = ",".join(issue["code"] for issue in semantic["issues"])
                        error_class = ("semantic_review_required" if semantic["status"] == "review_required"
                                       else "semantic_invalid")
                        final_result = _final_failure("validation_failed", validation_error)
            except (ValueError, TypeError, KeyError, ValidationError) as exc:
                validation_error = type(exc).__name__ + ": " + str(exc)[:300]
                error_class = "conversion_invalid" if raw_schema_valid else "schema_invalid"
    if final_result is None:
        code = "timeout" if error == "timeout" else "inference_failed" if error else "validation_failed"
        error_class = error_class or code
        final_result = _final_failure(code, validation_error or error or "raw output invalid")
    usage = call.get("usage")
    usage = {key: value for key, value in usage.items()
             if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
             and type(value) is int and value >= 0} if isinstance(usage, dict) else None
    return {"evaluation_version": EVALUATION_VERSION,
            "rules_sha256": rules_provenance()["sha256"], "request_id": request_id,
            "route": route, "mode": gold["request"]["mode"], "input_policy": input_policy,
            "strata": gold["strata"],
            "challenge_tags": gold.get("challenge_tags", []), "gold": gold["final"],
            "source_text": source_text, "_gold_source_text": scoring_source,
            "model_source_refs": ([gold["source"]] if input_policy == "request_only_base"
                                  and gold["request"]["mode"] == "extract_text"
                                  and source_text is not None and gold.get("source") else []),
            "raw_content": raw_content, "raw_object": raw_json,
            "redacted_reasoning_sha256": redacted_reasoning_sha256,
            "raw_parseable": raw_parseable, "raw_schema_valid": raw_schema_valid,
            "raw_recipe": raw_recipe, "raw_recipe_converted": raw_recipe_converted,
            "final_result": final_result, "final_recipe": final_recipe,
            "validation_error": validation_error,
            "error_class": error_class,
            "runner_error": error, "response_model": call.get("response_model"),
            "runner_error_detail": call.get("error_detail"),
            "usage": usage, "latency_ms": call.get("latency_ms"),
            "execution": call.get("execution"),
            "finish_reason": call.get("finish_reason"),
            "fallback": bool(call.get("fallback", False)),
            "fallback_outcome": call.get("fallback_outcome")}


def _ingredient_names(recipe: dict | None) -> Counter:
    return Counter(normalized_name(item["name"]) for item in recipe.get("ingredients", [])) if recipe else Counter()


def _gold_ingredients(gold: dict) -> Counter:
    return Counter(normalized_name(item["normalized_value"]) for item in
                   gold["metrics"]["ingredient_entities"])


def _task_names(output: dict, route: str) -> dict[str, str]:
    steps = output["steps"] if route == "layered" else output["recipe"]["tasks"]
    return {item["local_id"] if route == "layered" else item["id"]: normalized_name(item["name"])
            for item in steps}


def _task_identity(output: dict, route: str, ambiguous: set[str]) -> dict[str, str]:
    steps = output["steps"] if route == "layered" else output["recipe"]["tasks"]
    claims = {item["path"]: item.get("evidence", []) for item in output.get("claims", [])}
    result = {}
    for index, item in enumerate(steps):
        local_id = item["local_id"] if route == "layered" else item["id"]
        name = normalized_name(item["name"])
        if name not in ambiguous:
            result[local_id] = "name:" + name
            continue
        evidence = (item.get("name_evidence", []) if route == "layered" else
                    claims.get(f"tasks[{index}].name", []))
        if evidence:
            spans = [(span["start"], span["end"], span["quote"]) for span in evidence]
            result[local_id] = "span:" + _stable_span_key(spans)
        else:
            result[local_id] = "id:" + local_id
    return result


def _stable_span_key(spans: list[tuple[int, int, str]]) -> str:
    return hashlib.sha256(json.dumps(sorted(spans), ensure_ascii=False).encode()).hexdigest()


def _edges(output: dict | None, route: str, ambiguous: set[str] | None = None) -> set[tuple[str, str]]:
    if not output:
        return set()
    steps = output["steps"] if route == "layered" else output["recipe"]["tasks"]
    identities = _task_identity(output, route, ambiguous or set())
    result = set()
    for step in steps:
        successor = identities[step["local_id"] if route == "layered" else step["id"]]
        for dep in step.get("dependencies", []):
            before = dep["before"] if route == "layered" else dep
            if before in identities:
                result.add((identities[before], successor))
    return result


def _gold_explicit(gold: dict, field: str) -> list[dict]:
    return [item for item in gold["metrics"][field] if item["state"] == "explicit"]


def _predicted_fields(recipe: dict | None) -> tuple[dict, dict]:
    if not recipe:
        return {}, {}
    ingredients = {normalized_name(item["name"]): item for item in recipe["ingredients"]}
    tasks = {normalized_name(item["name"]): item for item in recipe["tasks"]}
    return ingredients, tasks


def _numeric_counts(rows: list[dict], layer: str) -> dict:
    correct = Counter()
    total = Counter()
    for row in rows:
        gold = row["gold"]
        if gold["kind"] != "recipe":
            continue
        recipe = row["raw_recipe"] if layer == "raw" else row["final_recipe"]
        ingredients, tasks = _predicted_fields(recipe)
        gold_output = gold["output"]
        gold_route = gold["route"]
        gold_ingredients = gold_output["ingredients"] if gold_route == "layered" else gold_output["recipe"]["ingredients"]
        gold_steps = gold_output["steps"] if gold_route == "layered" else gold_output["recipe"]["tasks"]
        for item in _gold_explicit(gold, "quantity_units"):
            total["quantity"] += 1
            total["unit"] += 1
            total["quantity_unit"] += 1
            match = re.match(r"ingredients\[(\d+)\]", item["field_path"])
            if match:
                name = normalized_name(gold_ingredients[int(match[1])]["name"])
                predicted = ingredients.get(name)
                matching_indices = [index for index, ingredient in enumerate(recipe["ingredients"])
                                    if normalized_name(ingredient["name"]) == name] if recipe else []
                if (predicted and len(matching_indices) == 1 and
                        f"ingredients[{matching_indices[0]}].quantity" not in
                        recipe.get("estimated_fields", [])):
                    expected = _canonical_quantity(item["normalized_value"])
                    actual = _canonical_quantity(predicted["quantity"] + predicted["unit"])
                    if isinstance(expected, tuple) and isinstance(actual, tuple):
                        if expected[0] == actual[0]:
                            correct["quantity"] += 1
                        if expected[1] == actual[1]:
                            correct["unit"] += 1
                        if expected == actual:
                            correct["quantity_unit"] += 1
        for item in _gold_explicit(gold, "durations"):
            total["duration"] += 1
            match = re.match(r"(?:tasks|steps)\[(\d+)\]", item["field_path"])
            if match:
                name = normalized_name(gold_steps[int(match[1])]["name"])
                predicted = tasks.get(name)
                matching_indices = [index for index, task in enumerate(recipe["tasks"])
                                    if normalized_name(task["name"]) == name] if recipe else []
                if (predicted and len(matching_indices) == 1 and
                        f"tasks[{matching_indices[0]}].duration_seconds" not in
                        recipe.get("estimated_fields", []) and
                        str(predicted["duration_seconds"]) == item["normalized_value"]):
                    correct["duration"] += 1
    combined_total = total["quantity"] + total["unit"] + total["duration"]
    return {"quantity": _rate(correct["quantity"], total["quantity"]),
            "unit": _rate(correct["unit"], total["unit"]),
            "quantity_unit": _rate(correct["quantity_unit"], total["quantity_unit"]),
            "duration": _rate(correct["duration"], total["duration"]),
            "combined": _rate(correct["quantity"] + correct["unit"] + correct["duration"],
                              combined_total)}


def _assertions(recipe: dict | None) -> set[str]:
    if not recipe:
        return set()
    values = set()
    for ingredient in recipe["ingredients"]:
        name = normalized_name(ingredient["name"])
        values.add("ingredient:" + name)
        if ingredient.get("quantity"):
            values.add("quantity:" + name + ":" + str(_canonical_quantity(
                ingredient["quantity"] + ingredient.get("unit", ""))))
    task_names = {task["id"]: normalized_name(task["name"]) for task in recipe["tasks"]}
    for task in recipe["tasks"]:
        name = normalized_name(task["name"])
        values.add("task:" + name)
        if task.get("duration_seconds") is not None:
            values.add("duration:" + name + ":" + str(task["duration_seconds"]))
        values.update("resource:" + name + ":" + key + ":" + str(amount)
                      for key, amount in task.get("resources", {}).items())
        values.update("dependency:" + task_names.get(dep, dep) + "->" + name
                      for dep in task.get("dependencies", []))
    return values


def _gold_recipe(row: dict) -> dict | None:
    gold = row["gold"]
    source = row.get("_gold_source_text", row["source_text"])
    if gold["kind"] != "recipe" or source is None:
        return None
    return _positive_output(gold["output"], gold["route"], source).model_dump(mode="json")


def _layer_counts(rows: list[dict], layer: str) -> dict:
    tp = fp = fn = 0
    unsupported = asserted = 0
    missed_edges = gold_edges = accepted_missed = accepted_edges = false_edges = 0
    for row in rows:
        gold = row["gold"]
        recipe = row["raw_recipe"] if layer == "raw" else row["final_recipe"]
        if gold["kind"] == "recipe":
            expected = _gold_ingredients(gold)
            predicted = _ingredient_names(recipe)
            tp += sum((expected & predicted).values())
            fp += sum((predicted - expected).values())
            fn += sum((expected - predicted).values())
            expected_edges = set()
            gold_names = list(_task_names(gold["output"], gold["route"]).values())
            raw_object = row.get("raw_object")
            route_shape = (isinstance(raw_object, dict) and
                           ((row["route"] == "direct" and isinstance(raw_object.get("recipe"), dict)
                             and isinstance(raw_object["recipe"].get("tasks"), list)) or
                            (row["route"] == "layered" and isinstance(raw_object.get("steps"), list))))
            predicted_output = raw_object if recipe and route_shape else None
            predicted_names = (list(_task_names(predicted_output, row["route"]).values())
                               if predicted_output and "contract_version" not in predicted_output else [])
            ambiguous = {name for name, count in (Counter(gold_names) + Counter(predicted_names)).items()
                         if count > 2 or gold_names.count(name) > 1 or predicted_names.count(name) > 1}
            identities = _task_identity(gold["output"], gold["route"], ambiguous)
            for edge in gold["metrics"]["critical_edges"]:
                before, after = edge["normalized_value"].split("->", 1)
                expected_edges.add((identities.get(before, "unmapped:" + before),
                                    identities.get(after, "unmapped:" + after)))
            observed = _edges(predicted_output, row["route"], ambiguous)
            missed_edges += len(expected_edges - observed)
            gold_edges += len(expected_edges)
            false_edges += len(observed - _edges(gold["output"], gold["route"], ambiguous))
            if recipe:
                accepted_missed += len(expected_edges - observed)
                accepted_edges += len(expected_edges)
        if recipe:
            claims = _assertions(recipe)
            reference = _assertions(_gold_recipe(row))
            asserted += len(claims)
            unsupported += len(claims - reference)
    return {"ingredient_entities": _f1(tp, fp, fn),
            "explicit_numeric": _numeric_counts(rows, layer),
            "unsupported_assertions_proxy": _rate(unsupported, asserted),
            "unsupported_assertions_per_request": {
                "unsupported_fields": unsupported, "requests": len(rows),
                "value": unsupported / len(rows) if rows else None,
                "display": "N/A" if not rows else None},
            "critical_missed_edges": _rate(missed_edges, gold_edges),
            "critical_missed_edges_on_recipe_outputs": _rate(accepted_missed, accepted_edges),
            "false_added_edges": false_edges,
            "source_support_manual_review_required": True}


def _summary_core(rows: list[dict]) -> dict:
    n = len(rows)
    eligible = [row for row in rows if row["gold"]["kind"] == "recipe"]
    e = len(eligible)
    accepted = [row for row in rows if row["final_result"]["status"] == "success"
                and row["final_recipe"] is not None]
    fallback = [row for row in rows if row["fallback"]]
    insufficient = [row for row in rows if row["gold"]["kind"] == "non_success"
                    and row["gold"]["expected_status"] == "insufficient_information"]
    correct_insufficient = sum(row["final_result"]["status"] == "insufficient_information"
                               and row["final_result"]["error_code"] == row["gold"]["expected_error_code"]
                               and row["final_result"]["recipe"] is None for row in insufficient)
    attempted = sum(isinstance(row["raw_object"], dict)
                    and "contract_version" not in row["raw_object"] for row in rows)
    usage_known = sum(isinstance(row.get("usage"), dict) and
                      all(type(row["usage"].get(key)) is int for key in (
                          "prompt_tokens", "completion_tokens")) for row in rows)
    usage_missing_success = sum(row.get("runner_error") is None and
                                isinstance(row.get("raw_content"), str) and
                                not (isinstance(row.get("usage"), dict) and
                                     all(type(row["usage"].get(key)) is int for key in (
                                         "prompt_tokens", "completion_tokens"))) for row in rows)
    result = {"population": {"N": n, "E": e, "A": len(accepted), "F": len(fallback)},
              "usage_coverage": _rate(usage_known, n),
              "usage_missing_requests": n - usage_known,
              "usage_missing_successful_calls": usage_missing_success,
              "raw": {"json_parseability": _rate(sum(row["raw_parseable"] for row in rows), n),
                      "extraction_schema_validity": _rate(sum(row["raw_schema_valid"] for row in rows), n),
                      "recipe_valid_per_N": _rate(sum(row.get("raw_recipe_converted", False) for row in rows), n),
                      "recipe_valid_per_E": _rate(sum(row.get("raw_recipe_converted", False)
                                                      for row in eligible), e),
                      "recipe_valid_per_attempted": _rate(sum(row.get("raw_recipe_converted", False)
                                                              for row in rows),
                                                          attempted)},
              "final": {"json_parseability": _rate(sum(row["final_result"] is not None for row in rows), n),
                        "schema_validity": _rate(sum(row["final_result"] is not None for row in rows), n),
                        "recipe_valid_per_N": _rate(len(accepted), n),
                        "recipe_valid_per_E": _rate(sum(row in accepted for row in eligible), e),
                        "recipe_valid_per_attempted": _rate(len(accepted), attempted)},
              "insufficient_recognition": _rate(correct_insufficient, len(insufficient)),
              "automatic_pass_per_N": _rate(len(accepted), n),
              "automatic_pass_per_E": _rate(sum(row in accepted for row in eligible), e),
              "fallback_per_N": _rate(len(fallback), n),
              "fallback_success_per_F": _rate(sum(row["fallback_outcome"] == "success"
                                                  for row in fallback), len(fallback)),
              "accepted_correctness_manual_review_required": True}
    result["raw"].update(_layer_counts(rows, "raw"))
    result["final"].update(_layer_counts(rows, "final"))
    return result


def summarize(rows: list[dict], *, dataset_version: str, config: dict) -> dict:
    if len({row["request_id"] for row in rows}) != len(rows):
        raise ValueError("duplicate evaluation request ID")
    slices = {}
    for dimension, field in (("mode", "mode"), ("input_class", "strata"),
                             ("challenge", "challenge_tags")):
        values = sorted({value for row in rows for value in (
            row[field] if isinstance(row[field], list) else [row[field]])})
        slices[dimension] = {value: _summary_core([row for row in rows if value in (
            row[field] if isinstance(row[field], list) else [row[field]])])
                             for value in values}
    return {"evaluation_version": EVALUATION_VERSION, "dataset_version": dataset_version,
            "rules_provenance": rules_provenance(),
            "config": config, "overall": _summary_core(rows), "slices": slices,
            "canonicalization": {"ingredient": "NFKC lowercase alphanumeric exact",
                                 "units": "g/kg and ml/l exact Decimal; other units exact",
                                 "duration": "exact seconds"},
            "unsupported_additions_method": "gold-assertion mismatch proxy; human source audit required"}


def paired_evaluate(gold_rows: list[dict], source_texts: list[str | None],
                    runner: Callable[[list[dict], str, str], dict],
                    *, dataset_version: str, config: dict,
                    gold_source_texts: list[str | None] | None = None,
                    input_policy: str = "given_source_diagnostic") -> dict:
    if len(gold_rows) != len(source_texts):
        raise ValueError("Gold and source text counts differ")
    gold_source_texts = gold_source_texts if gold_source_texts is not None else source_texts
    if len(gold_rows) != len(gold_source_texts):
        raise ValueError("Gold scoring source count differs")
    outputs = {route: [evaluate_one(gold, source, route, runner,
                                   gold_source_text=gold_source, input_policy=input_policy)
                       for gold, source, gold_source in zip(gold_rows, source_texts, gold_source_texts)]
               for route in ("direct", "layered")}
    ids = {route: [row["request_id"] for row in rows] for route, rows in outputs.items()}
    if ids["direct"] != ids["layered"] or len(set(ids["direct"])) != len(gold_rows):
        raise ValueError("A/B baseline must contain the same distinct Gold cases")
    reports = {route: summarize(rows, dataset_version=dataset_version, config=config)
               for route, rows in outputs.items()}
    paired = [{"case_id": direct["request_id"], "direct_status": direct["final_result"]["status"],
               "layered_status": layered["final_result"]["status"],
               "direct_error": direct["validation_error"] or direct["runner_error"],
               "layered_error": layered["validation_error"] or layered["runner_error"]}
              for direct, layered in zip(outputs["direct"], outputs["layered"])]
    return {"rows": outputs, "reports": reports, "paired": paired}


def run_baseline(database: Path, gold_dir: Path, config: BaselineConfig,
                 output_root: Path, version: str, *, runner_factory=OpenAICompatibleRunner) -> dict:
    """Evaluate only a frozen T10 Gold set; never create a baseline from fixtures."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid T12 baseline version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T12 baseline version already exists")
    if not database.is_file():
        raise ValueError("T03 source database is absent")
    gold, _, manifest, manifest_sha = _gold_snapshot(gold_dir)
    for row in gold:
        FinalReview.model_validate(row["final"])
    connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        gold_source_texts = [_record_text(row, connection)[0] for row in gold]
    finally:
        connection.close()
    model_source_texts = [row["request"]["text"] if row["request"]["mode"] == "extract_text"
                          else None for row in gold]
    with runner_factory(config) as runner:
        run = paired_evaluate(gold, model_source_texts, runner,
                              dataset_version=manifest["version"], config=config.model_dump(mode="json"),
                              gold_source_texts=gold_source_texts, input_policy=config.input_policy)
        execution = getattr(runner, "execution_provenance", None)
    if _gold_snapshot(gold_dir)[3] != manifest_sha:
        raise ValueError("T10 Gold manifest changed during evaluation")
    output_root.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    files = {}
    for route, rows in run["rows"].items():
        path = target / f"{route}.jsonl"
        path.write_text("".join(json.dumps({key: value for key, value in row.items()
                                             if not key.startswith("_")},
                                            ensure_ascii=False, sort_keys=True) + "\n"
                                for row in rows), encoding="utf-8")
        files[path.name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        (target / f"{route}-report.json").write_text(
            json.dumps(run["reports"][route], ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8")
    path = target / "paired.jsonl"
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                            for row in run["paired"]), encoding="utf-8")
    files[path.name] = {"count": len(run["paired"]),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    result = {"evaluation_version": EVALUATION_VERSION, "version": version,
              "rules_provenance": rules_provenance(),
              "gold_version": manifest["version"], "gold_manifest_sha256": manifest_sha,
              "config": config.model_dump(mode="json"), "files": files,
              "execution": execution,
              "case_count": len(gold), "same_case_ids_and_decoding": True,
              "human_semantic_review_complete": False}
    (target / "manifest.json").write_text(json.dumps(result, ensure_ascii=False,
                                                       sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return result
