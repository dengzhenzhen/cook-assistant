"""Score untouched App smoke generations and teachers against the same validation rows."""

import argparse
import json
import re
from pathlib import Path

from service.deepseek import AIError, parse_result
from service.schemas import Kitchen

from recipe_distillation.app_teacher_feasibility import _schedule

CHECKS = ("json", "parse_result", "name_match", "default_kitchen")


def indexed(path):
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        receipt = row.get("receipt") if isinstance(row, dict) else None
        if not isinstance(receipt, str) or not re.fullmatch("[0-9a-f]{64}", receipt):
            raise ValueError("Invalid receipt")
        if receipt in rows:
            raise ValueError("Duplicate receipt")
        rows[receipt] = row
    return rows


def reject_constant(_):
    raise ValueError("Invalid JSON number")


def assess(raw, name):
    if not isinstance(raw, str) or not isinstance(name, str) or not name:
        raise ValueError("Missing answer or reference name")
    result = dict.fromkeys(CHECKS, False)
    reasons = []
    result["reasons"] = reasons
    try:
        obj = json.loads(raw, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        reasons.append("invalid_json")
        return result
    result["json"] = True
    result["name_match"] = isinstance(obj, dict) and obj.get("name") == name
    if not result["name_match"]:
        reasons.append("name_missing_or_mismatch")
    try:
        parse_result(raw, "text")
    except (AIError, AttributeError, KeyError, ValueError, TypeError, OverflowError, RecursionError):
        reasons.append("app_validation_failed")
        return result
    result["parse_result"] = True
    schedule = _schedule(raw, Kitchen())
    result["default_kitchen"] = schedule["status"] == "feasible"
    if not result["default_kitchen"]:
        reasons.append(schedule.get("reason", schedule["status"]))
    return result


def score(data, output):
    refs = indexed(data / "validation.jsonl")
    predictions = indexed(output / "predictions.jsonl")
    if len(refs) != 4 or refs.keys() != predictions.keys():
        raise ValueError("Expected exactly four matching validation and prediction receipts")
    rows = []
    for receipt, ref in refs.items():
        answer = ref["messages"][-1]
        if answer["role"] != "assistant":
            raise ValueError("Missing teacher answer")
        rows.append({"receipt": receipt,
                     "student": assess(predictions[receipt]["prediction"], ref["name"]),
                     "teacher": assess(answer["content"], ref["name"])})
    counts = {side: {key: sum(row[side][key] for row in rows) for key in CHECKS}
              for side in ("student", "teacher")}
    return {"scope": "app_smoke_only", "count": len(rows), "passed": counts, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = score(args.data, args.output)
    except (OSError, ValueError, KeyError, TypeError, IndexError, RecursionError):
        print(json.dumps({"error": "invalid_or_unmatched_smoke_artifacts"}))
        return 1
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
