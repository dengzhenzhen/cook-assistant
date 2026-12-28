"""Engineering-only action coverage on a trusted, locally authored regex reference.

PYTHONPATH=backend python finetuning/scripts/score_app_action_coverage.py \
  --reference actions.json --validation validation.jsonl --predictions adapter.jsonl --output score.json
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from service.completion_json import strict_completion_json
from service.deepseek import AIError, parse_result

NEGATIVE = re.compile(r"不要|不必|不需要|不再|不用|无需|禁止|避免|省略|没有|没用|未曾|不可|不能|别|不(?!锈钢|断|停|时|粘锅)|未")
BREAK = re.compile(r"[，,。！；;、\n]")


def index(rows):
    result = {}
    for row in rows:
        key = row["receipt"]
        if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key) or key in result:
            raise ValueError("Invalid or duplicate receipt")
        result[key] = row
    if not result:
        raise ValueError("Empty input")
    return result


def rules(source, actions):
    if not isinstance(actions, list) or not actions:
        raise ValueError("Missing actions")
    for item in actions:
        if "start" in item or "end" in item:
            start, end = item["start"], item["end"]
            if not (type(start) is type(end) is int and 0 <= start < end <= len(source)):
                raise ValueError("Invalid evidence offsets")
            quote = source[start:end]
            if item.get("quote", quote) != quote:
                raise ValueError("Evidence mismatch")
        else:
            quote = item["quote"]
        if not isinstance(quote, str) or not quote.strip() or quote not in source:
            raise ValueError("Invalid evidence")
        food, action = re.compile(item["food_regex"]), re.compile(item["action_regex"])
        if food.search("") or action.search("") or all(
            NEGATIVE.fullmatch(part) for part in action.pattern.split("|")
        ):
            raise ValueError("Expected nonempty food and positive action rules")
        yield food, action


def covered(task, food, action):
    # Remove negated clauses before matching, so excluded foods do not provide evidence either.
    positive = "。".join(part for part in BREAK.split(task) if not NEGATIVE.search(part))
    return food.search(positive) is not None and action.search(positive) is not None


def check(raw, patterns):
    missing = list(range(1, len(patterns) + 1))
    result = dict(total=len(patterns), missing=missing, task_text_missing=missing, status="invalid_json")
    if not isinstance(raw, str):
        return result
    try:
        obj = strict_completion_json(raw)
    except (ValueError, RecursionError, OverflowError):
        return result
    tasks = obj.get("tasks")
    if isinstance(tasks, list):
        descriptions = ["。".join(t[k] for k in ("name", "notes") if isinstance(t.get(k), str))
                        for t in tasks if isinstance(t, dict)]
        result["task_text_missing"] = [
            i for i, pattern in enumerate(patterns, 1) if not any(covered(t, *pattern) for t in descriptions)
        ]
    try:
        parse_result(raw, "text")
    except (AIError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        result["status"] = "failed_parse"
    else:
        result.update(status="parsed", missing=result["task_text_missing"])
    return result


def score(reference, validation, predictions):
    inputs = {"reference": reference.read_bytes(), "validation": validation.read_bytes(),
              "predictions": predictions.read_bytes()}
    # Decode the array through the same duplicate-key and finite-number checks as predictions.
    actions = strict_completion_json(b'{"items":' + inputs["reference"] + b'}')
    if set(actions) != {"items"} or not isinstance(actions["items"], list):
        raise ValueError("Expected a reference array")
    ref = index(actions["items"])
    valid, pred = [index(strict_completion_json(line) for line in inputs[k].splitlines())
                   for k in ("validation", "predictions")]
    if not ref.keys() == valid.keys() == pred.keys():
        raise ValueError("Unmatched receipts")
    rows = []
    for line, (receipt, row) in enumerate(valid.items(), 1):
        message = row["messages"][1]
        if message["role"] != "user" or not isinstance(message["content"], str):
            raise ValueError("Invalid source")
        patterns = list(rules(message["content"], ref[receipt]["actions"]))
        rows.append(dict(line=line, receipt=receipt, **check(pred[receipt]["prediction"], patterns)))

    def summary(field):
        total = sum(r["total"] for r in rows)
        hits = total - sum(len(r[field]) for r in rows)
        complete = sum(not r[field] for r in rows)
        return dict(recipes=len(rows), complete=complete, complete_rate=complete / len(rows),
                    actions=total, covered=hits, micro_coverage=hits / total)

    return dict(scope="engineering_diagnostic_only", gold_eligible=False, index_base=1,
                sha256={k: hashlib.sha256(v).hexdigest() for k, v in inputs.items()},
                status_counts=dict(Counter(r["status"] for r in rows)),
                primary=summary("missing"), task_text_diagnostic=summary("task_text_missing"), rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("reference", "validation", "predictions", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    try:
        result = score(args.reference, args.validation, args.predictions)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2)
    except (OSError, ValueError, KeyError, TypeError, IndexError, re.error, RecursionError, OverflowError):
        parser.error("Invalid reference, unmatched inputs or unavailable output")
    print(json.dumps({k: result[k] for k in ("primary", "task_text_diagnostic")}))
