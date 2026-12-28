"""Independent structured-ingredient completeness checks for T05."""

import pytest

from recipe_distillation.collection import full_recipe_text


def test_placeholder_main_ingredient_and_navigation_are_not_full_recipe():
    summary = ("主料：待补充\n"
               "这是一条目录页介绍，不列出任何食品、数量或连续操作。"
               "读者可以切换分类，再加入收藏，随后查看更多文章；内容只是导航摘要。") * 2
    with pytest.raises(ValueError, match="missing_ingredients_section|missing_cooking_steps"):
        full_recipe_text(summary)


def test_wiki_navigation_list_is_not_cooking_steps():
    page = ("主料：豆腐一块\n"
            "这是一条目录页摘要，只提供索引和跳转。没有食谱正文，读者需要另外查找详细制作过程。\n"
            "#切换分类\n#加入收藏\n"
            "本页面仅是栏目导航，请转到其他页面查看完整内容。")
    with pytest.raises(ValueError, match="missing_cooking_steps"):
        full_recipe_text(page)
