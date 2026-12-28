import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import rebuild_app_inputs as pool  # noqa: E402


def test_pilot_and_stable_order(tmp_path):
    def row(name, text="煮熟"):
        return dict(name=name, source_id=name, group=name, text=text)

    pilot = row("汤")
    path = tmp_path / "reservations"
    path.write_text(json.dumps({"source": pilot}) + "\npartial")
    candidates = [
        dict(row("肉"), group="汤"),
        dict(row("汤"), group="肉"),
        row("饭", "洗净、煮熟"),
        row("蛋"),
        row("菜"),
    ]
    rows = pool.combine(candidates, path, 1)
    assert [item["name"] for item in rows] == ["汤", "蛋", "菜", "饭"]
    with pytest.raises(FileExistsError):
        pool.write(path, rows)
    with pytest.raises(ValueError):
        pool.combine([], path, 2)


def test_screen(tmp_path):
    triage = tmp_path / "exclude"
    triage.write_text(json.dumps({"results": [dict(name=f"旧菜{i}") for i in range(78)]}))

    def recipe(index, name):
        return dict(
            row_idx=index,
            truncated_cells=[],
            row=dict(
                name=name,
                dish=name,
                recipeIngredient=["鸡蛋2个", "盐少许"],
                recipeInstructions=[
                    "鸡蛋打散后加入少许盐搅拌至蛋液均匀。",
                    "油热倒入蛋液，翻炒至完全凝固再出锅装盘。",
                ],
            ),
        )

    rows = [recipe(i, name) for i, name in enumerate(["禁止转载", "旧菜1炒蛋", "炒蛋", "煎蛋"])]
    (tmp_path / "page.json").write_text(json.dumps({"rows": rows}))
    assert [r["name"] for r in pool.screen(tmp_path, triage)] == ["炒蛋"]
