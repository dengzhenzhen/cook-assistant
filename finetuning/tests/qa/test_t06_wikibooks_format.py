"""Independent Wikibooks structure boundaries with self-authored wikitext."""

import pytest

from recipe_distillation.cleaning import clean_text, quarantine_reason


@pytest.mark.parametrize("field", ["{{未展开的配料模板}}", "[[Category:食谱]]", "无"])
def test_wiki_ingredient_field_must_contain_actual_food(field):
    text = (f"主料：{field}\n"
            "# 先把这些材料切开备用。\n"
            "# 再把它们放入锅中煮2分钟。\n"
            "这段自编测试故意不列出具体食品和数量，仅提供占位内容与泛指操作。\n"
            "请另行查找真正的配料表和制作步骤。\n")
    assert quarantine_reason(text, clean_text(text),
                             "https://zh.wikibooks.org/w/index.php?oldid=12345") == (
                                 "missing_ingredients")


@pytest.mark.parametrize("url", [
    "https://example.org/recipe",
    "http://zh.wikibooks.org/w/index.php?oldid=12345",
    "https://zh.wikibooks.org/w/index.php?oldid=12345&extra=1",
    "https://zh.wikibooks.org.evil.test/w/index.php?oldid=12345",
])
def test_wiki_syntax_only_activates_for_exact_revision_origin(url):
    text = ("== 材料 ==\n* 豆腐 2 块\n* 青椒 1 个\n== 做法 ==\n"
            "# 先把豆腐切块，再把青椒洗净。\n"
            "# 锅中加入豆腐和青椒，倒入清水煮开。\n"
            "# 最后继续炖至变软，再盛入盘中。\n")
    assert quarantine_reason(text, clean_text(text), url) == "multiple_recipe_titles"
