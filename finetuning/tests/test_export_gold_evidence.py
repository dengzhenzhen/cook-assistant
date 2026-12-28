import copy
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import export_gold_evidence as export  # noqa: E402


def fixture():
    source = dict(
        source_id="s",
        source_version=1,
        family_id="f",
        raw_text="汤\n煮",
        raw_hash="hash",
        url="https://example.org",
    )
    steps = [
        dict(
            local_id=k,
            name=k,
            duration_seconds=60,
            duration_state="explicit",
            duration_evidence=[dict(start=2, end=3, quote="煮")],
        )
        for k in ("a", "b")
    ]
    output = dict(name="=汤", steps=steps, ingredients=[])
    label = dict(route="layered", model="teacher", model_revision="1", output=output)
    c = dict(
        database="first",
        task_id="task",
        payload=dict(label=label),
        t09=dict(status="semantic_pass", issues=[]),
    )
    return dict(source=source, candidates=[c, dict(c, database="second")])


def test_bom_blanks_dedup_and_safety(tmp_path):
    dest = tmp_path / "review.csv"
    report = dict(sources=[fixture()])
    assert export.export(report, dest) == 2
    assert dest.read_bytes().startswith(b"\xef\xbb\xbf")
    with dest.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["菜名"] == "'=汤" and row["依赖核对"] and not row["人工判断"] and not row["备注"]
    assert row["原文行号从一开始"] == "[2]" and row["原文偏移起含止不含"] == "[[2,3]]"
    assert row["databases"] == '["first","second"]'
    with pytest.raises(FileExistsError):
        export.export(report, dest)


def test_variants_and_unbound_evidence():
    first = fixture()
    second = fixture()
    second["source"]["source_version"] = 2
    change = copy.deepcopy(first["candidates"][0])
    change["payload"]["label"]["output"]["steps"][0]["duration_seconds"] = 120
    first["candidates"].append(change)
    records = list(export.rows(dict(sources=[first, second])))
    assert len(records) == 6 and all(r["同名多版本"] == "是" for r in records)
    first["source"]["raw_text"] = "坏"
    with pytest.raises(ValueError, match="evidence"):
        list(export.rows(dict(sources=[first])))


@pytest.mark.parametrize("s", ["\t=1", "  +foo", "-123", "@x", "＝foo", "\ufeff=foo"])
def test_protect(s):
    assert export.protect(s).startswith("'")
