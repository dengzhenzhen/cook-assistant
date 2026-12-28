"""T09 conservative checks for unreviewed T08 teacher candidates."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from cook_scheduler.engine import SchedulingError, generate_plan
from cook_scheduler.models import Request
from pydantic import ValidationError
from service.schemas import DEFAULT_CAPACITIES

from .output_contract import (
    RESOURCE_ALIASES,
    DirectOutput,
    InsufficientSource,
    LayeredOutput,
    _evidence_clauses,
    convert_direct,
    convert_layered,
)

RULE_VERSION = "t09-1.1"
NEGATION = re.compile(r"(?:不要|无需|不需要|别|禁止|未|没有|不放|不加)")
DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(小时|分钟|分|秒钟|秒)")
ACTION = re.compile(r"翻炒|搅拌|预热|浸泡|泡发|加入|切|打|焖|炖|煮|蒸|烤|泡|炒|煎|拌|炸")
DURATION_SCALE = {"小时": 3600, "分钟": 60, "分": 60, "秒钟": 1, "秒": 1}


def _issue(code: str, path: str, evidence: list[dict] | None = None) -> dict:
    return {"code": code, "field_path": path, "evidence": evidence or []}


def _converter_code(error: Exception) -> str:
    message = str(error).lower()
    for needle, code in (
        ("cyclic", "dependency_cycle"), ("unknown dependency", "unknown_reference"),
        ("unknown hold", "unknown_reference"), ("unknown resource hold", "unknown_reference"),
        ("unknown continuous", "unknown_reference"), ("span", "evidence_mismatch"),
        ("source evidence", "evidence_missing"), ("quantity", "numeric_unsupported"),
        ("duration", "numeric_unsupported"), ("resource counted", "resource_double_count"),
        ("duplicate resource", "resource_double_count"),
        ("resource", "resource_invalid"), ("continuous", "continuity_invalid"),
    ):
        if needle in message:
            return code
    return "contract_invalid"


def _spans(spans: Any) -> list[dict]:
    return spans if isinstance(spans, list) else []


def _near_negation(quote: str, term: str) -> bool:
    for match in re.finditer(re.escape(term), quote):
        if NEGATION.search(quote[max(0, match.start() - 5):match.start()]):
            return True
    return False


def _duration_attached(name: str, seconds: int, evidence: list[dict], names: list[str]) -> bool:
    """The closest preceding named operation must own the cited duration."""
    for span in evidence:
        for clause in _evidence_clauses(span["quote"]):
            operations = sorted(
                ((match.start(), match.end(), candidate) for candidate in names
                 for match in re.finditer(re.escape(candidate), clause)),
                key=lambda item: item[0],
            )
            for match in DURATION.finditer(clause):
                measured = int(float(match[1]) * DURATION_SCALE[match[2]])
                previous = [item for item in operations if item[0] < match.start()]
                if measured == seconds and previous and previous[-1][2] == name:
                    owner = previous[-1]
                    if any(owner[1] <= action.start() < match.start()
                           for action in ACTION.finditer(clause)):
                        continue
                    if not _near_negation(clause, name):
                        return True
    return False


def _normalized_action(text: str) -> str:
    return re.sub(r"[好完了将用把]", "", text)


def _relation_status(evidence: list[dict], before: str, after: str) -> str:
    quote = " ".join(item["quote"] for item in evidence)
    normalized = _normalized_action(quote)
    left, right = _normalized_action(before).strip(), _normalized_action(after).strip()
    if not left or not right or left == right:
        return "uncertain"
    first, second = normalized.find(left), normalized.find(right)
    if first < 0 or second < 0:
        return "uncertain"
    # A shared substring cannot establish an ordering between distinct steps.
    if first < second + len(right) and second < first + len(left):
        return "uncertain"
    return "supported" if first < second else "contradicted"


def _group_operations_ordered(evidence: list[dict], names: list[str]) -> bool:
    quote = _normalized_action(" ".join(item["quote"] for item in evidence))
    positions = [quote.find(_normalized_action(name)) for name in names]
    return all(position >= 0 for position in positions) and positions == sorted(positions)


def _semantic_issues(output: dict, route: str) -> tuple[list[dict], list[dict]]:
    invalid: list[dict] = []
    review: list[dict] = []
    if route == "layered":
        ingredients = output["ingredients"]
        steps = output["steps"]
        for index, item in enumerate(ingredients):
            if item["quantity_state"] == "explicit" and any(
                _near_negation(clause, item["name"])
                for span in _spans(item.get("quantity_evidence", []))
                for clause in _evidence_clauses(span["quote"])
            ):
                invalid.append(_issue("negated_ingredient", f"ingredients[{index}].quantity",
                                      item["quantity_evidence"]))
        names = [step["name"] for step in steps]
        ids = {step["local_id"]: step["name"] for step in steps}
        for index, step in enumerate(steps):
            if step["duration_state"] == "explicit" and not _duration_attached(
                step["name"], step["duration_seconds"], step["duration_evidence"], names,
            ):
                invalid.append(_issue("duration_wrong_operation", f"steps[{index}].duration_seconds",
                                      step["duration_evidence"]))
            for resource_index, resource in enumerate(step.get("resources", [])):
                if any(_near_negation(span["quote"], resource["alias"])
                       for span in resource["evidence"]):
                    invalid.append(_issue("negated_resource",
                                          f"steps[{index}].resources[{resource_index}]",
                                          resource["evidence"]))
            for dep_index, dep in enumerate(step.get("dependencies", [])):
                if dep["before"] in ids:
                    relation = _relation_status(dep["evidence"], ids[dep["before"]], step["name"])
                    if relation != "supported":
                        issue = _issue("dependency_order_contradicted" if relation == "contradicted"
                                       else "dependency_relation_uncertain",
                                       f"steps[{index}].dependencies[{dep_index}]", dep["evidence"])
                        (invalid if relation == "contradicted" else review).append(issue)
        for index, group in enumerate(output.get("continuous_groups", [])):
            if any(local not in ids for local in group["task_ids"]) or not _group_operations_ordered(
                group["evidence"], [ids[local] for local in group["task_ids"] if local in ids],
            ):
                invalid.append(_issue("continuity_operations_missing", f"continuous_groups[{index}]",
                                      group["evidence"]))
    else:
        recipe = output["recipe"]
        claims = {claim["path"]: claim for claim in output["claims"]}
        names = [step["name"] for step in recipe["tasks"]]
        ids = {step["id"]: step["name"] for step in recipe["tasks"]}
        for index, item in enumerate(recipe["ingredients"]):
            claim = claims.get(f"ingredients[{index}].quantity", {})
            spans = _spans(claim.get("evidence"))
            if claim.get("state") == "explicit" and any(
                _near_negation(clause, item["name"])
                for span in spans for clause in _evidence_clauses(span["quote"])
            ):
                invalid.append(_issue("negated_ingredient", f"ingredients[{index}].quantity", spans))
        for index, step in enumerate(recipe["tasks"]):
            path = f"tasks[{index}].duration_seconds"
            claim = claims.get(path, {})
            spans = _spans(claim.get("evidence"))
            if claim.get("state") == "explicit" and not _duration_attached(
                step["name"], step["duration_seconds"], spans, names,
            ):
                invalid.append(_issue("duration_wrong_operation", path, spans))
            for resource in step.get("resources", {}):
                path = f"tasks[{index}].resources.{resource}"
                spans = _spans(claims.get(path, {}).get("evidence"))
                aliases = [alias for alias, canonical in RESOURCE_ALIASES.items()
                           if canonical == resource]
                if any(_near_negation(span["quote"], alias)
                       for span in spans for alias in aliases):
                    invalid.append(_issue("negated_resource", path, spans))
            for dep_index, before in enumerate(step.get("dependencies", [])):
                path = f"tasks[{index}].dependencies[{dep_index}]"
                spans = _spans(claims.get(path, {}).get("evidence"))
                if before in ids:
                    relation = _relation_status(spans, ids[before], step["name"])
                    if relation != "supported":
                        issue = _issue("dependency_order_contradicted" if relation == "contradicted"
                                       else "dependency_relation_uncertain", path, spans)
                        (invalid if relation == "contradicted" else review).append(issue)
        for index, group in enumerate(recipe.get("continuous_groups", [])):
            path = f"continuous_groups[{index}]"
            spans = _spans(claims.get(path, {}).get("evidence"))
            if any(local not in ids for local in group["task_ids"]) or not _group_operations_ordered(
                spans, [ids[local] for local in group["task_ids"] if local in ids],
            ):
                invalid.append(_issue("continuity_operations_missing", path, spans))
    return invalid, review


def validate_candidate(raw_text: str, candidate: dict, *,
                       capacities: dict[str, int] | None = None,
                       cook_count: int = 1) -> dict:
    """Return a queue decision; semantic pass still requires T10 human review."""
    issues: list[dict] = []
    if (candidate.get("candidate_version") != "t08-1.0" or
            candidate.get("status") != "pending_t09_t10_review" or
            candidate.get("training_eligible") is not False or
            candidate.get("route") not in ("direct", "layered") or
            candidate.get("raw_hash") != hashlib.sha256(raw_text.encode()).hexdigest()):
        issues.append(_issue("candidate_envelope_invalid", "candidate"))
        return _result("label_invalid", "quarantine", "not_checked", issues)
    route: Literal["direct", "layered"] = candidate["route"]
    output = candidate.get("output")
    try:
        if route == "direct":
            recipe = convert_direct(raw_text, DirectOutput.model_validate(output))
        else:
            recipe = convert_layered(raw_text, LayeredOutput.model_validate(output))
    except InsufficientSource:
        return _result("review_required", "human_review", "not_checked",
                       [_issue("source_insufficient", "output")])
    except (ValueError, TypeError, KeyError, ValidationError) as error:
        return _result("label_invalid", "quarantine", "not_checked",
                       [_issue("unknown_reference" if isinstance(error, KeyError)
                               else _converter_code(error), "output")])
    if candidate.get("converted_recipe") != recipe.model_dump(mode="json"):
        return _result("label_invalid", "quarantine", "not_checked",
                       [_issue("converted_recipe_mismatch", "converted_recipe")])
    invalid, review = _semantic_issues(output, route)
    if invalid:
        return _result("label_invalid", "quarantine", "not_checked", invalid + review)
    kitchen = DEFAULT_CAPACITIES.copy() if capacities is None else capacities
    if set(kitchen) - DEFAULT_CAPACITIES.keys() or any(
        type(value) is not int or value < 0 for value in kitchen.values()
    ):
        raise ValueError("invalid kitchen capacities")
    request = Request(tasks=recipe.tasks, holds=recipe.holds,
                      continuous_groups=recipe.continuous_groups,
                      capacities=kitchen, cook_count=cook_count)
    try:
        generate_plan(request, time_limit_seconds=2)
        feasibility = "feasible"
    except SchedulingError as error:
        message = str(error)
        feasibility = ("insufficient_resources" if message.startswith("insufficient resource") else
                       "infeasible_kitchen" if message.startswith("infeasible") else "not_determined")
    return _result("review_required" if review else "semantic_pass",
                   "human_review", feasibility, review)


def _result(status: str, destination: str, feasibility: str, issues: list[dict]) -> dict:
    return {"rule_version": RULE_VERSION, "status": status, "destination": destination,
            "feasibility": feasibility, "issues": issues,
            "training_eligible": False}
