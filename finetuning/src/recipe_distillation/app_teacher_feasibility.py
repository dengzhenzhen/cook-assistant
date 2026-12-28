"""T09 diagnostic scheduling of revalidated App teacher replies."""

from __future__ import annotations

import json

from cook_scheduler.engine import SchedulingError, generate_plan
from cook_scheduler.models import Request
from service.deepseek import AIError, name_only_result, parse_result
from service.schemas import DEFAULT_CAPACITIES, Kitchen

from .output_contract import RESOURCE_ALIASES

APP_RESOURCES = frozenset(RESOURCE_ALIASES.values())


def _schedule(content: str, kitchen: Kitchen) -> dict:
    try:
        if name_only_result(content) is not None:
            return {"status": "name_only_requires_search"}
        recipe = parse_result(content, "text")
        resources = {key for task in recipe.tasks for key in task.resources}
        resources.update(hold.resource for hold in recipe.holds)
        if resources - APP_RESOURCES:
            return {"status": "invalid_recipe", "reason": "unknown_resource"}
        request = Request(tasks=recipe.tasks, holds=recipe.holds, continuous_groups=recipe.continuous_groups,
                          capacities=kitchen.capacities, cook_count=kitchen.cook_count,
                          max_holding_seconds={recipe.recipe_id: recipe.max_holding_seconds})
    except (AIError, ValueError, AttributeError, TypeError, KeyError):
        return {"status": "invalid_recipe", "reason": "app_validation_failed"}
    try:
        generate_plan(request, time_limit_seconds=2)
    except SchedulingError as error:
        message = str(error)
        if message.startswith("insufficient resource "):
            return {"status": "insufficient_resources", "resource": message.split()[2].rstrip(":")}
        if message.startswith("infeasible"):
            return {"status": "infeasible_kitchen"}
        return {"status": "not_determined"}
    return {"status": "feasible"}


def app_feasibility(sheet: dict, capacities: dict | None = None, cook_count: int = 1) -> dict:
    """Keep the provider and canonical outcomes separate, without generated App identifiers."""
    capacities = DEFAULT_CAPACITIES.copy() if capacities is None else capacities
    if (not isinstance(capacities, dict) or set(capacities) - APP_RESOURCES or
            any(type(value) is not int for value in capacities.values()) or type(cook_count) is not int):
        raise ValueError("invalid App kitchen resource or capacity")
    kitchen = Kitchen(capacities=capacities, cook_count=cook_count)
    return {
        "version": "app-teacher-feasibility-1",
        "receipt_sha256": sheet["receipt_sha256"], "capture_sha256": sheet["capture_sha256"],
        "capacities": kitchen.capacities, "cook_count": kitchen.cook_count,
        "raw": _schedule(sheet["raw_answer"], kitchen),
        "projection": _schedule(json.dumps(sheet["canonical_answer"], ensure_ascii=False), kitchen),
        "training_eligible": False, "gold_eligible": False,
    }
