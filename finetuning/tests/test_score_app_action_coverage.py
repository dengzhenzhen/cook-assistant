import json
import runpy
from pathlib import Path

import pytest

from test_app_teacher import record

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/score_app_action_coverage.py"))
score = module["score"]


def inputs(tmp_path):
    paths = [tmp_path / p for p in ("ref", "val", "pred")]
    raw = json.loads(record()["response"]["answer_content"])
    raw["tasks"][1]["notes"] = "将鸡蛋不断翻炒"
    good = json.dumps(raw)
    raw["tasks"][1]["dependencies"] = ["missing"]
    results = [good, json.dumps(raw), '{"tasks":[],"tasks":[]}', '{"a":NaN}']
    refs, vals, preds = [], [], []
    for i, answer in enumerate(results):
        receipt = f"{i:064x}"
        refs.append(dict(receipt=receipt, actions=[
            dict(start=0, end=2, food_regex="鸡蛋", action_regex="翻炒"),
            dict(quote="加盐", food_regex="盐", action_regex="加")]))
        vals.append(dict(receipt=receipt, messages=[{}, dict(role="user", content="鸡蛋翻炒，加盐")]))
        preds.append(dict(receipt=receipt, prediction=answer))
    paths[0].write_text(json.dumps(refs))
    for path, rows in zip(paths[1:], [vals, preds[::-1]]):
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return paths


def test_fixed_denominator_separate_diagnostic_and_no_text(tmp_path):
    result = score(*inputs(tmp_path))
    assert result["primary"] == dict(recipes=4, complete=0, complete_rate=0, actions=8,
                                     covered=1, micro_coverage=1/8)
    assert result["task_text_diagnostic"]["covered"] == 2
    assert result["status_counts"] == {"parsed": 1, "failed_parse": 1, "invalid_json": 2}
    assert result["rows"][0]["missing"] == [2]
    assert result["rows"][1]["missing"] == [1, 2]
    assert "鸡蛋" not in json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize("problem", ["duplicate", "missing", "quote", "offset", "negated"])
def test_reject_invalid_reference(tmp_path, problem):
    paths = inputs(tmp_path)
    refs = json.loads(paths[0].read_text())
    if problem == "duplicate":
        refs.append(refs[0])
    elif problem == "missing":
        refs.pop()
    elif problem == "offset":
        refs[0]["actions"][0]["end"] = 99
    elif problem == "negated":
        refs[0]["actions"][0]["action_regex"] = "没有|没用"
    else:
        refs[0]["actions"][1]["quote"] = "虚构"
    paths[0].write_text(json.dumps(refs))
    with pytest.raises(ValueError):
        score(*paths)


def test_matching_requires_one_task_and_positive_action():
    patterns = list(module["rules"]("肉丝翻炒", [dict(quote="肉丝翻炒", food_regex="肉丝", action_regex="翻炒")]))
    for tasks in ([{"name": "切肉丝"}, {"name": "翻炒"}], [{"name": "肉丝", "notes": "不要翻炒"}]):
        assert module["check"](json.dumps(dict(tasks=tasks)), patterns)["task_text_missing"] == [1]
