import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "finetuning"


@pytest.fixture
def replay(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "src"))
    return runpy.run_path(str(ROOT / "scripts/replay_app_schedule.py"))["replay"]


def write(path, records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


def test_local_replay_matches_receipts_and_never_exports_private_content(tmp_path, replay):
    raw = json.dumps({
        "name": "炒鸡蛋", "servings": 1,
        "ingredients": [{"name": "鸡蛋", "quantity": 2, "unit": "个"}],
        "tasks": [
            {"id": "beat", "recipe_id": "recipe", "name": "打蛋",
             "duration_seconds": 30, "dependencies": []},
            {"id": "fry", "recipe_id": "recipe", "name": "炒熟",
             "duration_seconds": 90, "dependencies": ["beat"],
             "resources": {"burner": 1, "wok": 1}},
        ],
    })
    answers = [raw, raw, '{"a":1,"a":2}', '{"a":NaN}', '[]', '{}', '{"a":']
    refs = [{"receipt": f"{n:064x}", "messages": [{}, {"role": "user", "content":
             "切肉丝，下锅炒肉丝。" if n == 1 else "仅本地可见"}]} for n in range(len(answers))]
    preds = [{"receipt": ref["receipt"], "prediction": answer} for ref, answer in zip(refs, answers)]
    report = replay(write(tmp_path / "v", refs), write(tmp_path / "p", reversed(preds)))
    assert report["counts"] == {"scheduled": 1, "review": 1, "invalid_json": 4, "failed_parse": 1}
    assert report["rows"][1]["reasons"][0]["code"] == "explicit_step_missing"
    for private in ("肉丝", "仅本地可见", "炒鸡蛋"):
        assert private not in json.dumps(report, ensure_ascii=False)


@pytest.mark.parametrize("ids", [[0], [0, 0], [0, 2], [0, 1, 2]])
def test_replay_rejects_unmatched_or_duplicate_receipts(tmp_path, ids, replay):
    with pytest.raises(ValueError, match="receipt"):
        replay(write(tmp_path / "v", [{"receipt": f"{n:064x}"} for n in range(2)]),
               write(tmp_path / "p", [{"receipt": f"{n:064x}"} for n in ids]))
