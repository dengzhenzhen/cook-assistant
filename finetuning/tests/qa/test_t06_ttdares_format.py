"""Independent plain-text material evidence checks with self-authored inputs."""

import pytest

from recipe_distillation.cleaning import clean_text, quarantine_reason


@pytest.mark.parametrize("material", [
    "[[Category:食譜2026]]",
    "{{食材列表2026}}",
    "更多文章2026",
])
def test_untrusted_material_line_is_not_a_recipe_ingredient(material):
    text = ("菜譜摘要\n材料：\n" + material + "\n作法：\n"
            "1. 先把它切開放入容器。\n"
            "2. 再加入水煮熟取出即可。\n"
            "本文僅為頁面導航與摘要，沒有實際食材名稱或用量資料；請另行查找全文。\n")
    assert quarantine_reason(text, clean_text(text),
                             "https://www.ttdares.gov.tw/ws.php?id=4052") == (
                                 "missing_ingredients")
