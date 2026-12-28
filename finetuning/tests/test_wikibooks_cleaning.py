"""Synthetic Wikibooks wikitext structure checks; no upstream recipe prose."""

import pytest

from recipe_distillation.cleaning import CLEAN_VERSION, clean_text, quarantine_reason

URL = "https://zh.wikibooks.org/w/index.php?oldid=12345"


def _reason(raw: str, url: str = URL) -> str | None:
    return quarantine_reason(raw, clean_text(raw), url)


def test_fixed_revision_accepts_single_recipe_headings_and_wiki_steps():
    raw = ("== 材料 ==\n* 豆腐 2 块\n* 青椒 1 个\n== 做法 ==\n"
           "# 先把豆腐切块，再把青椒洗净。\n"
           "# 锅中加入豆腐和青椒，倒入清水煮开。\n"
           "# 最后继续炖至变软，再盛入盘中。\n")
    assert CLEAN_VERSION == "t06-1.2"
    assert _reason(raw) is None
    assert _reason(raw, "https://example.org/recipe") == "multiple_recipe_titles"
    assert clean_text(raw) == raw


def test_fixed_revision_accepts_prose_under_one_method_and_circled_flow():
    prose = ("== 菜名的来历 ==\n这是一段说明，不是第二种做法。\n"
             "== 菜名做法 ==\n=== 所需材料 ===\n* 豆腐 2 块\n* 青椒 1 个\n"
             "=== 做法 ===\n先将豆腐切开，青椒洗净备用。\n"
             "再把豆腐加入锅中煮熟，随后倒入盘中。\n")
    circled = ("原料/调料]\n豆腐 2 块，青椒 1 个。\n[制作流程]\n"
               "①把豆腐切成小块，放在碗中。\n"
               "②在锅中加入清水煮沸，倒入豆腐。\n"
               "③放入青椒继续炖，再盛到盘中。\n"
               "这是一段只用于结构测试的自编单菜流程说明。\n")
    assert _reason(prose) is None
    assert _reason(circled) is None


def test_fixed_revision_quarantines_two_methods_and_single_step_summary():
    mixed = ("== 白豆浆 ==\n=== 食材 ===\n* 黄豆 2 份\n=== 做法 ===\n"
             "# 泡豆后放入锅中煮开。\n# 再加入清水搅拌。\n"
             "== 黑豆浆 ==\n=== 食材 ===\n* 黑豆 2 份\n=== 做法 ===\n"
             "# 泡豆后放入锅中煮开。\n# 再加入清水搅拌。\n")
    summary = ("原料：豆腐 2 块，青椒 1 个。\n"
               "做法：把豆腐切丁，再加入调味料拌匀即可。\n"
               "这只是一个简短的一行操作说明，没有第二个有结构的操作步骤。\n"
               "这段自编说明为了测试长度门而增加，并不提供任何额外操作。\n")
    assert _reason(mixed) == "multiple_recipe_titles"
    assert _reason(summary) == "missing_steps"


def test_fixed_revision_rejects_navigation_lists_and_missing_ingredients():
    navigation = ("主料：豆腐 2 块，青椒 1 个。\n"
                  "# 切换分类进入下一页。\n# 加入收藏后查看其他文章。\n"
                  "这段是栏目摘要，未给出具体的烹饪流程和操作顺序。\n"
                  "这段自编说明为了测试长度门而增加，并不提供任何额外操作。\n")
    missing = ("== 做法 ==\n# 先切豆腐再加入锅中。\n"
               "# 再把清水煮开，最后倒入盘中。\n"
               "这一段自编文本故意没有列出任何食品清单。\n"
               "这段说明只为了测试完整长度，不是材料列表或操作。\n")
    assert _reason(navigation) == "missing_steps"
    assert _reason(missing) == "missing_ingredients"


def test_fixed_revision_does_not_count_empty_ingredient_sections():
    steps = ("# 先将豆腐切开并放入锅中煮熟。\n"
             "# 随后加入清水，再倒入盘中晾凉。\n"
             "这段自编文字只用于验证空材料区不会被误认为完整菜谱。\n"
             "它补足长度门的测试文本，但没有增添材料信息。\n")
    heading = "== 材料 ==\n== 做法 ==\n" + steps
    bracket = "[原料/调料]\n待补充\n[制作流程]\n" + steps
    field = "主料：待补充\n" + steps
    assert _reason(heading) == "missing_ingredients"
    assert _reason(bracket) == "missing_ingredients"
    assert _reason(field) == "missing_ingredients"


@pytest.mark.parametrize("ingredient", [
    "{{未展开的材料模板}}", "[[Category:豆腐]]", "无",
    "{{配方|豆腐=2块}}", "[[分类:材料列表]]",
])
def test_fixed_revision_rejects_markup_or_empty_ingredient_fields(ingredient):
    steps = ("# 先将豆腐切开并放入锅中煮熟。\n"
             "# 随后加入清水，再倒入盘中晾凉。\n"
             "这段自编文字只用于长度测试，不能提供缺失的材料证据。\n"
             "它也不能替代具体食材清单，且不构成另一个操作步骤。\n")
    assert _reason(f"主料：{ingredient}\n{steps}") == "missing_ingredients"
    assert _reason(f"== 材料 ==\n* {ingredient}\n== 做法 ==\n{steps}") == "missing_ingredients"
    assert _reason(f"[原料/调料]\n* {ingredient} 2个\n[制作流程]\n{steps}") == (
        "missing_ingredients"
    )


def test_fixed_revision_keeps_visible_ingredient_link_label():
    raw = ("主料：[[w:豆腐|豆腐]] 2 块，[[w:青椒|青椒]] 1 个。\n"
           "# 先把豆腐切块，再把青椒洗净。\n"
           "# 锅中加入豆腐和青椒，倒入清水煮开。\n"
           "# 最后继续炖至变软，再盛入盘中。\n")
    assert _reason(raw) is None
