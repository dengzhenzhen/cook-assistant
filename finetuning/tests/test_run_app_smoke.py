import json
import runpy
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/run_app_smoke.py"
smoke = runpy.run_path(str(SCRIPT))


def test_generation_excludes_answer_and_respects_context():
    feature = {"prefix_tokens": 2, "input_ids": [1, 2, 3, 4]}
    assert smoke["prompt"](feature, 4096) == ([1, 2], 2048)
    assert smoke["prompt"](feature, 4) == ([1, 2], 2)


def test_app_rows_require_expected_size_and_fields(tmp_path):
    path = tmp_path / "train.jsonl"
    row = {"messages": [], "receipt": "r", "mode": "m", "group": "g"}
    path.write_text(json.dumps(row))
    assert smoke["read_rows"](path, 1) == [row]
    with pytest.raises(ValueError):
        smoke["read_rows"](path, 8)
    path.write_text("{}")
    with pytest.raises(ValueError):
        smoke["read_rows"](path, 1)


def test_failed_run_is_recorded_and_never_overwritten(tmp_path, monkeypatch):
    output = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--data", str(tmp_path), "--output", str(output)])

    def fail(*args):
        raise ValueError("bad data")

    monkeypatch.setitem(smoke["main"].__globals__, "run", fail)
    with pytest.raises(ValueError, match="bad data"):
        smoke["main"]()
    assert json.loads((output / "metrics.json").read_text())["status"] == "failed"
    with pytest.raises(FileExistsError):
        smoke["main"]()


def test_batch_left_padding_excludes_all_answers_and_limits_longest_prompt():
    features = [{"input_ids": [1] * size + [88, 99], "prefix_tokens": size}
                for size in (1, 2, 3, 5)]
    ids, masks, limit = smoke["padded_prompts"](features, 6, 0)
    assert limit == 1
    assert ids == masks == [[0, 0, 0, 0, 1], [0, 0, 0, 1, 1],
                            [0, 0, 1, 1, 1], [1, 1, 1, 1, 1]]
    assert smoke["padded_prompts"](features, 4096, 0)[2] == 2048
    with pytest.raises(ValueError, match="generation space"):
        smoke["padded_prompts"](features, 5, 0)
