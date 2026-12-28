"""Replay App predictions locally without inference or service startup.

PYTHONPATH=backend:finetuning/src python finetuning/scripts/replay_app_schedule.py \
  --validation validation.jsonl --predictions adapter.jsonl --output replay.json
"""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from cook_scheduler import Plan, Request
from fastapi import HTTPException
from service.app import schedule
from service.completion_json import strict_completion_json
from service.deepseek import AIError, parse_result
from service.schemas import Kitchen

from recipe_distillation.semantic_validation import (
    RULE_VERSION,
    missing_explicit_edges,
    missing_explicit_steps,
)


def indexed(path):
    raw = path.read_bytes()
    rows = {}
    for line in raw.splitlines():
        row = strict_completion_json(line)
        key = row.get("receipt")
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key) or key in rows:
            raise ValueError("invalid or duplicate receipt")
        rows[key] = row
    if not rows:
        raise ValueError("empty input")
    return rows, hashlib.sha256(raw).hexdigest()


def check(source, prediction):
    if not isinstance(prediction, str):
        return {"status": "invalid_json"}
    try:
        strict_completion_json(prediction)
    except (ValueError, RecursionError, OverflowError):
        return {"status": "invalid_json"}
    try:
        recipe = parse_result(prediction, "text")
    except (AIError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        return {"status": "failed_parse"}
    issues = missing_explicit_edges(source, recipe) + missing_explicit_steps(source, recipe)
    if issues:
        return {"status": "review", "reasons": [
            {"code": i["code"], "field_path": i["field_path"],
             "spans": [[s["start"], s["end"]] for s in i["evidence"]]} for i in issues]}
    kitchen = Kitchen()
    try:
        request = Request(tasks=recipe.tasks, holds=recipe.holds, continuous_groups=recipe.continuous_groups,
                          capacities=kitchen.capacities, cook_count=kitchen.cook_count,
                          max_holding_seconds={recipe.recipe_id: recipe.max_holding_seconds})
    except ValueError:
        return {"status": "invalid_request"}
    try:
        tasks = Plan.model_validate(schedule(request)).tasks
    except HTTPException as error:
        if error.status_code not in (409, 422):
            raise
        return {"status": "conflict" if error.status_code == 409 else "invalid_request"}
    times = {t.task_id: t for t in tasks}
    if (len(times) != len(tasks) or set(times) != {t.id for t in recipe.tasks}
            or any(times[p].end_seconds > times[t.id].start_seconds
                   for t in recipe.tasks for p in t.dependencies)):
        return {"status": "invalid_plan"}
    return {"status": "scheduled"}


def replay(validation, predictions):
    refs, reference_hash = indexed(validation)
    answers, prediction_hash = indexed(predictions)
    if refs.keys() != answers.keys():
        raise ValueError("unmatched receipts")
    rows = []
    for n, (key, ref) in enumerate(refs.items(), 1):
        message = ref["messages"][1]
        if message["role"] != "user" or not isinstance(message["content"], str) or not message["content"].strip():
            raise ValueError("missing validation source")
        result = check(message["content"], answers[key]["prediction"])
        rows.append({"line": n, "receipt": key, **result})
    return {"rule_version": RULE_VERSION, "scope": "offline_schedule_handler_only",
            "validation_sha256": reference_hash, "predictions_sha256": prediction_hash,
            "total": len(rows), "counts": dict(Counter(r["status"] for r in rows)), "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("validation", "predictions", "output"):
        parser.add_argument("--" + flag, required=True, type=Path)
    args = parser.parse_args()
    try:
        report = replay(args.validation, args.predictions)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2)
    except (ValueError, KeyError, IndexError, TypeError, OSError, RecursionError):
        parser.error("invalid inputs, mismatched receipts or unavailable output")
    print(json.dumps(report["counts"]))


if __name__ == "__main__":
    main()
