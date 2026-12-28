import json
import runpy
from pathlib import Path

import pytest

from test_app_teacher import record

score = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/score_app_smoke.py"))["score"]


def write(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


@pytest.fixture
def samples(tmp_path):
    raw = record()["response"]["answer_content"]
    refs = [{"receipt": f"{i:064x}", "name": "炒鸡蛋",
             "messages": [{"role": "assistant", "content": raw}]} for i in range(4)]
    write(tmp_path / "validation.jsonl", refs)
    return [{"receipt": row["receipt"], "prediction": raw} for row in refs]


def test_score_matches_by_receipt_without_repair_or_text_disclosure(tmp_path, samples):
    samples[0]["prediction"] = "```json\n" + samples[0]["prediction"] + "\n```"
    samples[1]["prediction"] = '{"name":"炒鸡蛋"}'
    samples[2]["prediction"] = samples[2]["prediction"].replace("炒鸡蛋", "其他")
    samples[3]["prediction"] = samples[3]["prediction"].replace("wok", "oven")
    write(tmp_path / "predictions.jsonl", reversed(samples))
    result = score(tmp_path, tmp_path)
    assert result["passed"]["student"] == {
        "json": 3, "parse_result": 2, "name_match": 2, "default_kitchen": 1}
    assert set(result["passed"]["teacher"].values()) == {4}
    assert result["rows"][0]["student"]["reasons"] == ["invalid_json"]
    assert "炒鸡蛋" not in json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize("case", ["missing", "duplicate", "unexpected"])
def test_rejects_unmatched_predictions(tmp_path, samples, case):
    if case == "missing":
        samples.pop()
    elif case == "duplicate":
        samples[-1] = samples[0]
    else:
        samples[-1]["receipt"] = "f" * 64
    write(tmp_path / "predictions.jsonl", samples)
    with pytest.raises(ValueError):
        score(tmp_path, tmp_path)
