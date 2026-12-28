"""Self-authored fixtures exercise the offline packer only."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pack_app_sft as packer  # noqa: E402


def fixture():
    source = dict(
        name="炒鸡蛋",
        text="鸡蛋打散炒熟",
        group="test",
        source_id="test",
        source_url="https://example.org",
    )
    answer = json.dumps(
        dict(
            name="炒鸡蛋",
            servings=1,
            ingredients=[dict(name="鸡蛋", quantity=2, unit="个")],
            tasks=[
                dict(
                    id="fry",
                    recipe_id="recipe",
                    name="炒鸡蛋",
                    duration_seconds=90,
                    resources={"wok": 1},
                )
            ],
        )
    )
    usage = dict(
        prompt_tokens=100,
        prompt_cache_hit_tokens=0,
        prompt_cache_miss_tokens=100,
        completion_tokens=200,
        total_tokens=300,
    )
    response = dict(
        id="fixture",
        model="deepseek-flash",
        usage=usage,
        choices=[dict(finish_reason="stop", message=dict(role="assistant", content=answer))],
    )
    return dict(
        source=source,
        request_sha256=packer.sha(json.dumps(packer.payload(source["text"]), ensure_ascii=False)),
        endpoint=packer.URL,
        model=response["model"],
        status=200,
        accepted=True,
        reason=None,
        response=response,
        answer=answer,
        usage=usage,
        usage_known=True,
        started="2026-12-13T03:00:00+08:00",
        finished="2026-12-13T03:00:02+08:00",
        reserved_micro_cny=50000,
        cost_micro_cny=900,
    )


def test_shortfall_and_tampering(tmp_path, monkeypatch):
    monkeypatch.setattr(
        packer, "mask_assistant_answer", lambda *args: dict(input_ids=[1], answer_tokens_with_eos=1)
    )
    args = SimpleNamespace(
        inputs=tmp_path / "inputs",
        records=tmp_path / "records",
        output=tmp_path / "out",
        validation=16,
        normalize_optional=False,
        app_defaults=False,
    )
    row = fixture()
    args.inputs.write_text(json.dumps(row["source"]))
    args.records.write_text(
        "\n".join(
            json.dumps(dict(row, **change))
            for change in [
                {},
                {},
                {"cost_micro_cny": 0},
                {"answer": "{}"},
                {"request_sha256": "bad"},
                {"source": dict(row["source"], text="other")},
            ]
        )
    )
    report = packer.pack(args, None, {})
    assert report["shortfall"] == 2015
    assert report["rejected"] == dict(
        duplicate_group=1,
        usage_mismatch=1,
        answer_mismatch=1,
        request_mismatch=1,
        source_mismatch=1,
    )
    assert sorted(p.name for p in args.output.iterdir()) == ["report.json", "unpublished.jsonl"]


def test_projection():
    answer = fixture()["answer"]
    assert json.loads(packer.projection(answer, "炒鸡蛋"))["ingredients"][0]["quantity"] == "2"
    for bad in [
        answer.replace("wok", "other"),
        answer.replace("90", "NaN"),
        answer.replace("90", '90, "duration_seconds": 90'),
    ]:
        with pytest.raises(ValueError):
            packer.projection(bad, "炒鸡蛋")
    with pytest.raises(ValueError, match="unrelated_name"):
        packer.projection(answer, "红烧鱼")


def test_optional_fields_preserved_outside_labels(monkeypatch):
    monkeypatch.setattr(
        packer, "mask_assistant_answer", lambda *args: dict(input_ids=[1], answer_tokens_with_eos=1)
    )
    row = fixture()
    obj = json.loads(row["answer"])
    obj["ingredients"][0]["note"] = "拌匀"
    obj["max_holding_seconds"] = None
    raw = json.dumps(obj)
    row.update(accepted=False, reason="validation: test", answer=raw)
    row["response"]["choices"][0]["message"]["content"] = raw
    sources = {"test": row["source"]}
    with pytest.raises(ValueError, match="collector_validation"):
        packer.validate(row, sources, None)
    item = packer.validate(row, sources, None, True)
    assert item["removed_optional_fields"] == {
        "ingredients.0.note": "拌匀",
        "max_holding_seconds": None,
    }
    assert row["answer"] == raw
    assert item["messages"][-1]["content"] == packer.projection(fixture()["answer"], "炒鸡蛋")
    row["reason"] = "unknown_usage"
    with pytest.raises(ValueError, match="unknown_usage"):
        packer.validate(row, sources, None, True)


@pytest.mark.parametrize("servings", [None, "适量"])
def test_app_defaults(servings, monkeypatch):
    monkeypatch.setattr(
        packer, "mask_assistant_answer", lambda *args: dict(input_ids=[1], answer_tokens_with_eos=1)
    )
    row = fixture()
    obj = json.loads(row["answer"])
    obj.update(servings=servings, estimated_fields=["tasks"])
    obj["ingredients"][0]["unit"] = None
    raw = json.dumps(obj)
    row.update(accepted=False, reason="validation: test", answer=raw)
    row["response"]["choices"][0]["message"]["content"] = raw
    with pytest.raises(ValueError, match="collector_validation"):
        packer.validate(row, {"test": row["source"]}, None, True)
    item = packer.validate(row, {"test": row["source"]}, None, app_defaults=True)
    output = json.loads(item["messages"][-1]["content"])
    assert output["servings"] == 2
    assert output["estimated_fields"] == ["tasks", "servings"]
    assert output["ingredients"][0]["unit"] == ""
    assert item["removed_optional_fields"] == {
        "servings": servings,
        "estimated_fields": ["tasks"],
        "ingredients.0.unit": None,
    }
    assert row["answer"] == raw


@pytest.mark.parametrize(
    "text", ["适合3人", "两个人吃", "份数：4", "做五份", "三口之家", "２ 至 ４ 人份"]
)
def test_no_override_of_explicit_servings(text):
    obj = json.loads(fixture()["answer"])
    obj["servings"] = None
    with pytest.raises(ValueError, match="explicit_servings"):
        packer.normalize(json.dumps(obj), text, True, True)


def test_no_clipping_or_optional_changes():
    obj = json.loads(fixture()["answer"])
    obj.update(servings=30, max_holding_seconds=None)
    obj["ingredients"][0]["note"] = "保留"
    with pytest.raises(ValueError, match="collector_validation"):
        packer.normalize(json.dumps(obj), "炒蛋", False, True)
