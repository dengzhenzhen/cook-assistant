"""Self-authored plain-text examples for the inspected TTDARES documents."""

import pytest

from recipe_distillation.cleaning import clean_text, quarantine_reason

URL = "https://www.ttdares.gov.tw/ws.php?id=4052"
RECIPE = ("香蔥小餅\n材料：\n麵粉300公克、青蔥6支、水150公克。\n"
          "作法：\n1. 將麵粉與水拌勻，揉成麵糰。\n"
          "2. 青蔥洗淨切碎，加入麵糰再次搓揉。\n"
          "3. 鍋中加入油，放入麵餅煎至熟透。\n"
          "此段自編文字只為長度門測試，不提供額外的食材或步驟。\n")


def reason(raw: str, url: str = URL) -> str | None:
    return quarantine_reason(raw, clean_text(raw), url)


def test_inspected_plain_text_is_accepted_without_changing_raw():
    assert reason(RECIPE) is None
    assert clean_text(RECIPE) == RECIPE
    assert reason(RECIPE, "https://www.ttdares.gov.tw/ws.php?id=4055") == (
        "missing_ingredients"
    )


@pytest.mark.parametrize("url", [
    "https://www.ttdares.gov.tw/ws.php?id=4055",
    "http://www.ttdares.gov.tw/ws.php?id=4052",
    "https://evil.example/ws.php?id=4052",
    "https://www.ttdares.gov.tw/other.php?id=4052",
    "https://www.ttdares.gov.tw/ws.php?id=4052&print=Y",
])
def test_plain_text_branch_is_exactly_scoped(url):
    assert reason(RECIPE, url) == "missing_ingredients"


def test_multiple_methods_and_missing_ingredient_stay_quarantined():
    assert reason(RECIPE + "材料：\n豆腐2塊。\n作法：\n1. 切豆腐。\n2. 煮豆腐。\n") == (
        "multiple_recipe_titles"
    )
    assert reason(RECIPE.replace("麵粉300公克、青蔥6支、水150公克。", "待補充。")) == (
        "missing_ingredients"
    )
    missing_main = RECIPE.replace("麵粉300公克、青蔥6支、水150公克。",
                                  "無。\n調味料：\n鹽2小匙。")
    assert reason(missing_main) == "missing_ingredients"


@pytest.mark.parametrize("material", [
    "[[Category:食譜2026]]", "{{食材列表2026}}", "更多文章2026",
    "無2026", "麵粉2026", "[[Category:食譜]] 麵粉300公克",
])
def test_material_needs_visible_food_and_real_quantity(material):
    raw = RECIPE.replace("麵粉300公克、青蔥6支、水150公克。", material)
    assert reason(raw) == "missing_ingredients"


def test_numbered_steps_must_be_ordered_and_operational():
    assert reason(RECIPE.replace("2. 青蔥", "4. 青蔥")) == "missing_steps"
    inert = RECIPE.replace("1. 將麵粉與水拌勻，揉成麵糰。", "1. 這是目錄介紹。")
    inert = inert.replace("2. 青蔥洗淨切碎，加入麵糰再次搓揉。", "2. 參考其他文章。")
    assert reason(inert) == "missing_steps"
    navigation = RECIPE.replace("1. 將麵粉與水拌勻，揉成麵糰。", "1. 點擊分類查看文章。")
    navigation = navigation.replace("2. 青蔥洗淨切碎，加入麵糰再次搓揉。",
                                    "2. 加入收藏再切換頁面。")
    assert reason(navigation) == "missing_steps"
