"""Generate deterministic paired A/B text-only output examples."""

import json
from pathlib import Path

from recipe_distillation.output_contract import (
    DirectOutput,
    LayeredOutput,
    convert_direct,
    convert_layered,
)

TEXT = (
    "番茄炒蛋，2人份。鸡蛋2个，番茄1个。"
    "切番茄1分钟。打鸡蛋1分钟。"
    "切好番茄、打好鸡蛋后，立即用炒锅翻炒2分钟。"
)


def span(quote):
    start = TEXT.index(quote)
    return {"start": start, "end": start + len(quote), "quote": quote}


def claim(path, quote, state="explicit"):
    return {"path": path, "state": state, "evidence": [span(quote)]}


DIRECT = {
    "output_version": "1.0",
    "recipe": {
        "recipe_id": "local", "name": "番茄炒蛋", "servings": 2,
        "ingredients": [
            {"name": "鸡蛋", "quantity": "2", "unit": "个"},
            {"name": "番茄", "quantity": "1", "unit": "个"},
        ],
        "tasks": [
            {"id": "cut", "recipe_id": "local", "name": "切番茄", "duration_seconds": 60},
            {"id": "beat", "recipe_id": "local", "name": "打鸡蛋", "duration_seconds": 60},
            {"id": "fry", "recipe_id": "local", "name": "翻炒", "duration_seconds": 120,
             "dependencies": ["cut", "beat"], "resources": {"wok": 1}},
        ],
        "source_type": "text", "confirmed": False, "estimated_fields": [],
    },
    "claims": [
        claim("name", "番茄炒蛋"), claim("servings", "2人份"),
        claim("ingredients[0].name", "鸡蛋2个"),
        claim("ingredients[0].quantity", "鸡蛋2个"),
        claim("ingredients[0].unit", "鸡蛋2个"),
        claim("ingredients[1].name", "番茄1个"),
        claim("ingredients[1].quantity", "番茄1个"),
        claim("ingredients[1].unit", "番茄1个"),
        claim("tasks[0].name", "切番茄1分钟"),
        claim("tasks[0].duration_seconds", "切番茄1分钟"),
        claim("tasks[1].name", "打鸡蛋1分钟"),
        claim("tasks[1].duration_seconds", "打鸡蛋1分钟"),
        claim("tasks[2].name", "翻炒2分钟"),
        claim("tasks[2].duration_seconds", "翻炒2分钟"),
        claim("tasks[2].dependencies[0]", "切好番茄、打好鸡蛋后"),
        claim("tasks[2].dependencies[1]", "切好番茄、打好鸡蛋后"),
        claim("tasks[2].resources.wok", "用炒锅翻炒2分钟"),
    ],
}

LAYERED = {
    "output_version": "1.0", "name": "番茄炒蛋", "name_evidence": [span("番茄炒蛋")],
    "servings": 2, "servings_state": "explicit", "servings_evidence": [span("2人份")],
    "ingredients": [
        {"name": "鸡蛋", "name_evidence": [span("鸡蛋2个")],
         "quantity_raw": "2", "unit": "个", "quantity_state": "explicit",
         "quantity_evidence": [span("鸡蛋2个")]},
        {"name": "番茄", "name_evidence": [span("番茄1个")],
         "quantity_raw": "1", "unit": "个", "quantity_state": "explicit",
         "quantity_evidence": [span("番茄1个")]},
    ],
    "steps": [
        {"local_id": "cut", "name": "切番茄", "name_evidence": [span("切番茄1分钟")],
         "duration_seconds": 60, "duration_state": "explicit",
         "duration_evidence": [span("切番茄1分钟")]},
        {"local_id": "beat", "name": "打鸡蛋", "name_evidence": [span("打鸡蛋1分钟")],
         "duration_seconds": 60, "duration_state": "explicit",
         "duration_evidence": [span("打鸡蛋1分钟")]},
        {"local_id": "fry", "name": "翻炒", "name_evidence": [span("翻炒2分钟")],
         "duration_seconds": 120, "duration_state": "explicit",
         "duration_evidence": [span("翻炒2分钟")],
         "resources": [{"alias": "炒锅", "evidence": [span("用炒锅翻炒2分钟")]}],
         "dependencies": [
             {"before": "cut", "evidence": [span("切好番茄、打好鸡蛋后")]},
             {"before": "beat", "evidence": [span("切好番茄、打好鸡蛋后")]},
         ]},
    ],
}


def main():
    direct = convert_direct(TEXT, DirectOutput.model_validate(DIRECT))
    layered = convert_layered(TEXT, LayeredOutput.model_validate(LAYERED))
    if direct.model_dump(mode="json") != layered.model_dump(mode="json"):
        raise RuntimeError("paired routes do not yield the same Recipe")
    path = Path("finetuning/examples/t07_pair.json")
    path.write_text(json.dumps({"source_text": TEXT, "direct": DIRECT, "layered": LAYERED,
                                "expected_recipe": direct.model_dump(mode="json")},
                               ensure_ascii=False, indent=2) + "\n")
    print(path)


if __name__ == "__main__":
    main()
