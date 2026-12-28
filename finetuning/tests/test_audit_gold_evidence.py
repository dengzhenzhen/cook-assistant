import csv
import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_gold_evidence as target  # noqa: E402


@pytest.fixture
def sheet(tmp_path, monkeypatch):
    records = [dict.fromkeys(target.IDENTITY, "id") for _ in range(2)]
    for i, row in enumerate(records):
        row.update(
            field_path=f"steps[{i}].duration_seconds",
            候选值="=危险",
            人工判断="",
            备注="",
            T09状态="review_required",
            T09该字段提示="",
            T09全局提示="[]",
            依赖核对="",
            同名多版本="否",
        )
    monkeypatch.setattr(target, "rows", lambda report: records)
    table = [list(records[0])] + [[target.protect(v) for v in row.values()] for row in records]

    def run():
        path = tmp_path / "sheet.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as out:
            csv.writer(out).writerows(table)
        result = target.audit(dict(t06_manifest_sha256="m"), path)
        assert result["worksheet_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        return result

    return table, run


def test_sorted_and_disputed(sheet, tmp_path):
    table, run = sheet
    table[1], table[2] = table[2], table[1]
    table[1][table[0].index("人工判断")] = "需修改"
    result = run()
    assert result["issues"] == dict(blank=1, disputed=1, missing_dispute_note=1, t09_unresolved=2)
    assert result["records"][0]["field_path"] == "steps[1].duration_seconds"
    assert not result["gold_eligible"] and not result["signed"]
    target.write(result, tmp_path / "out")
    with pytest.raises(FileExistsError):
        target.write(result, tmp_path / "out")


@pytest.mark.parametrize(
    "case", ["header", "extra", "short", "duplicate", "missing", "change", "identity", "decision"]
)
def test_rejected(sheet, case):
    table, run = sheet
    if case == "header":
        table[0][0] = "other"
    elif case == "extra":
        table[1].append("")
    elif case == "short":
        table[1].pop()
    elif case == "duplicate":
        table[2] = table[1]
    elif case == "missing":
        table.pop()
    elif case == "change":
        table[1][table[0].index("候选值")] = "=危险"
    elif case == "identity":
        table[1][0] = "new"
    else:
        table[1][table[0].index("人工判断")] = "通过"
    with pytest.raises(ValueError):
        run()
