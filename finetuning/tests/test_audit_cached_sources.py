import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_cached_sources as audit  # noqa: E402


def item(i, author="测试作者", **kwargs):
    row = dict(
        name="家常炒蛋",
        dish="炒 蛋",
        description="",
        author=author,
        recipeIngredient=["蛋"],
        recipeInstructions=["打散炒熟"],
    )
    return dict(row_idx=i, row=dict(row, **kwargs), truncated_cells=[])


def test_counts_and_exclusions(tmp_path):
    page = tmp_path / "a.json"
    page.write_text(json.dumps(dict(rows=[item(1), item(2, "另一作者"), item(3, dish="炒蛋羹")])))
    training = [dict(name="家常炒蛋", source_id="xcf-1")]
    report = audit.check(tmp_path, {"鸡蛋": {"炒蛋"}}, training, [], [dict(name="炒蛋")])
    dish = report["dishes"][0]
    assert dish["distinct_known_authors"] == 2 and dish["distinct_bodies"] == 1
    assert dish["excluded_by"] == ["old78", "train"]
    assert "测试作者" not in json.dumps(report, ensure_ascii=False)
    assert report["formal_coverage_credit"] == 0
    assert len(dish["candidates"]) == 2
    with pytest.raises(ValueError):
        audit.check(tmp_path, {}, [], [dict(name="炒蛋", source_id="xcf-9")], [])


@pytest.mark.parametrize(
    "text", ["不得商用", "请勿用于训练", "微信联系", "token=abcd", "13800000000", "不允许转载"]
)
def test_filter(text):
    assert audit.candidate(item(1, description=text)) is None


def test_missing_or_truncated():
    assert audit.candidate(item(1, recipeInstructions=[""])) is None
    assert audit.candidate(dict(item(1), truncated_cells=["description"])) is None
