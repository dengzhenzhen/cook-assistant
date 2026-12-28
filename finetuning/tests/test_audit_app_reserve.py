import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_app_reserve as audit  # noqa: E402


def item(name, group):
    return dict(
        receipt=audit.sha(audit.compact(dict(id=group))),
        source_id=group,
        group=group,
        source_url="https://example.org/" + group,
        name=name,
        messages=[{}, dict(content=name + "\n食材：鸡蛋\n做法：炒熟")],
    )


def test_normalized_keys():
    left = dict(audit.keys(item("鸡 蛋", "a")))
    right = dict(audit.keys(item("鸡-蛋", "b")))
    assert left["name"] == right["name"] and left["receipt"] != right["receipt"]
    assert left["body"] == dict(audit.keys(item("炒蛋", "c")))["body"]


def test_other_evaluation_and_unpublished_are_distinct(tmp_path):
    def write(path, row):
        dest = tmp_path / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(row) + "\n")

    reserved = item("鸡蛋", "a")
    for split in ("train", "validation"):
        for folder in ("app-smoke-v1", "app-smoke-v2", "app-2k-v1/pack-v1"):
            write(f"data/{folder}/{split}.jsonl", item("炒蛋", "b"))
    for path in ("app-2k-eval-v1/adapter", "app-2k-eval-v1/base", "app-2k-v1/predictions"):
        write(f"artifacts/{path}.jsonl", dict(receipt=reserved["receipt"]))
    write("data/app-2k-v1/check-2016/unpublished.jsonl", reserved)
    write("data/app-2k-v1/pack-v1/manifest.json", {})
    write("data/app-2k-v1/live/records.jsonl", dict(response=dict(id="a")))
    result = audit.inspect(tmp_path, [reserved])
    assert result["previously_screened_unpublished"] == 1
    assert result["without_detected_overlap"] == 0
    assert result["overlap_counts"] == dict(receipt=1, body=1, steps=1)
    assert len(result["candidates"][0]["overlap"]["receipt"]) == 3
    assert not result["gold_eligible"]


def test_wrong_pack_size(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "dataset", lambda data: ([], []))
    (tmp_path / "pack-v1").mkdir()
    (tmp_path / "pack-v1/manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="pack size"):
        audit.replay(tmp_path, None)
