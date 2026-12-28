"""Conservative structure checks for fixed Chinese Wikibooks recipe revisions."""

from __future__ import annotations

import re

REVISION_URL = re.compile(r"^https://zh\.wikibooks\.org/w/index\.php\?oldid=[1-9]\d*$")
HEADING = re.compile(r"^\s*(={2,4})\s*([^=\n]+?)\s*\1\s*$")
FIELD = re.compile(r"^\s*(?:主料|配料|原料|材料|食材)[：:]\s*(\S.*)$")
BRACKET_INGREDIENT = re.compile(r"^\s*\[?原料/调料\]\s*$")
BRACKET_STEPS = re.compile(r"^\s*\[制作流程\]\s*$")
WIKI_STEP = re.compile(r"^\s*#(?!#)\s*\S")
CIRCLED_STEP = re.compile(r"^\s*[①②③④⑤⑥⑦⑧⑨⑩]\S")
ACTION = ("切", "搅拌", "拌", "煮", "炸", "炒", "烧", "蒸", "加", "放", "倒", "腌", "煎", "炖", "洗")
NAVIGATION = ("分类", "收藏", "栏目", "导航", "目录", "跳转", "点击", "查看", "浏览", "页面", "文章")
INGREDIENT_TITLE = re.compile(r"(?:材料|原料|食材|主料|配料|輔料|辅料|調味料|调味料)")
STEP_TITLE = re.compile(r"^(?:做法|步驟|步骤|方法|制作方法|製作方法|制作步骤|製作步驟)$")
NON_RECIPE_TITLE = re.compile(r"(?:材料|原料|食材|主料|配料|做法|方法|步骤|步驟|介紹|介绍|來歷|来历|歷史|历史|參考|参考|廚具|厨具|調味料|调味料)")
PLACEHOLDER = re.compile(r"^\s*(?:待补充|待更新|暂无|未提供|点击|查看|詳見|详见)")
EMPTY_INGREDIENT = re.compile(r"^(?:无|無|暂无|暫無|待补充|待補充|待更新|未提供)[。.!！]?$")
TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
WIKI_LINK = re.compile(r"\[\[([^\]]+)\]\]")
BARE_QUANTITY = re.compile(r"\d+(?:\.\d+)?\s*(?:克|千克|公斤|斤|两|個|个|份|块|片|瓶|勺|毫升|升|g|kg|ml)?", re.I)


def visible_ingredient(value: str) -> bool:
    """Require displayed ingredient text; template/category markup is not evidence."""
    while True:
        stripped = TEMPLATE.sub("", value)
        if stripped == value:
            break
        value = stripped
    if "{{" in value or "}}" in value:
        return False

    def display_link(match: re.Match[str]) -> str:
        parts = match.group(1).split("|")
        target = parts[0].strip()
        if target.lower().startswith(("category:", "分类:", "分類:", "file:", "image:")):
            return ""
        if ":" in target and len(parts) == 1:
            return ""
        return parts[-1].strip()

    value = WIKI_LINK.sub(display_link, value)
    value = re.sub(r"^\s*[*;:#]+\s*", "", value).strip(" '，,；;：:。.!！")
    value = BARE_QUANTITY.sub("", value).strip(" '，,；;：:。.!！")
    if PLACEHOLDER.match(value) or EMPTY_INGREDIENT.fullmatch(value):
        return False
    if value.lower().startswith(("category:", "分类:", "分類:")):
        return False
    return re.search(r"[A-Za-z\u4e00-\u9fff]", value) is not None


def is_fixed_revision(url: str | None) -> bool:
    return isinstance(url, str) and REVISION_URL.fullmatch(url) is not None


def quarantine_reason(text: str) -> str | None:
    """Recognize headings/lists without rendering or changing source wikitext."""
    lines = text.splitlines()
    headings = []
    for index, line in enumerate(lines):
        match = HEADING.fullmatch(line)
        if match:
            headings.append((index, len(match.group(1)), match.group(2).strip()))
    top_recipes = [title for _, level, title in headings if level == 2 and
                   not NON_RECIPE_TITLE.search(title)]
    ingredient_headings = [(index, level) for index, level, title in headings
                           if INGREDIENT_TITLE.search(title)]
    step_headings = [(index, level) for index, level, title in headings
                     if STEP_TITLE.fullmatch(title)]
    if (len(top_recipes) > 1 or
            len(ingredient_headings) > 1 and len(step_headings) > 1):
        return "multiple_recipe_titles"

    has_field = False
    for line in lines:
        field = FIELD.match(line)
        if field and visible_ingredient(field.group(1)):
            has_field = True
    has_bracket_ingredients = False
    for index, line in enumerate(lines):
        if BRACKET_INGREDIENT.match(line):
            following = next((end for end, item in enumerate(lines[index + 1:], index + 1)
                              if BRACKET_STEPS.match(item) or HEADING.fullmatch(item)), len(lines))
            if any(any(char.isdigit() for char in item) and visible_ingredient(item)
                   for item in lines[index + 1:following]):
                has_bracket_ingredients = True
    has_heading_ingredients = False
    for index, level in ingredient_headings:
        following = next((end for end, depth, _ in headings if end > index and depth <= level),
                         len(lines))
        section = [line.strip() for line in lines[index + 1:following] if line.strip()]
        if any((line.startswith("*") or any(char.isdigit() for char in line)) and
               not HEADING.fullmatch(line) and visible_ingredient(line) for line in section):
            has_heading_ingredients = True
    if not (has_field or has_bracket_ingredients or has_heading_ingredients):
        return "missing_ingredients"

    def real_action(line: str) -> bool:
        return not any(word in line for word in NAVIGATION) and any(
            word in line for word in ACTION)

    wiki_steps = [line for line in lines if WIKI_STEP.match(line) and real_action(line)]
    circled = [line for line in lines if CIRCLED_STEP.match(line) and real_action(line)]
    if len(wiki_steps) >= 2 or len(circled) >= 2 and any(
            BRACKET_STEPS.match(line) for line in lines):
        return None
    if step_headings:
        for index, level in step_headings:
            following = next((end for end, depth, _ in headings if end > index and depth <= level),
                             len(lines))
            paragraphs = [line.strip() for line in lines[index + 1:following]
                          if line.strip() and not HEADING.fullmatch(line)]
            if sum(real_action(line) for line in paragraphs) >= 2:
                return None
    return "missing_steps"
