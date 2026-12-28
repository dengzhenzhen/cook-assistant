"""Conservative plain-text structure checks for four inspected TTDARES documents."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

DOCUMENT_IDS = frozenset({"4052", "4053", "3195", "2423"})
MATERIAL = re.compile(r"^材料[：:]\s*$")
METHOD = re.compile(r"^(?:作法|做法)[：:]\s*$")
SECTION = re.compile(r"^(?:材料|作法|做法|調味料|调味料|醃料|腌料)[：:]\s*$")
STEP = re.compile(r"^([1-9]\d*)[.、)]\s*(\S.*)$")
ACTION = re.compile(r"[洗切煮煎炸炒燜焖拌攪搅揉蒸煲燒烧加放倒醃腌滾滚泡燙烫抹撈捞壓压桿擀]")
PLACEHOLDER = re.compile(r"^(?:无|無|暂无|暫無|待补充|待補充|未提供)(?:\s|[。.!！]|$)")
NAVIGATION = re.compile(r"分類|分类|收藏|頁面|页面|目錄|目录|文章|點擊|点击|查看")
INGREDIENT_QUANTITY = re.compile(
    r"[\u4e00-\u9fff]{1,20}\s*\d+(?:[.．]\d+)?\s*"
    r"(?:公克|千克|公斤|毫升|公升|湯匙|茶匙|大匙|小匙|克|斤|兩|两|盒|隻|只|支|條|条|片|把|碗|杯|匙|份|塊|块|g|kg|ml)",
    re.I,
)


def concrete_primary_ingredient(line: str) -> bool:
    return (not PLACEHOLDER.match(line) and not NAVIGATION.search(line)
            and not any(markup in line for markup in ("[[", "]]", "{{", "}}"))
            and INGREDIENT_QUANTITY.search(line) is not None)


def is_inspected_document(url: str | None) -> bool:
    if not isinstance(url, str):
        return False
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "www.ttdares.gov.tw"
            or parsed.path != "/ws.php" or parsed.fragment):
        return False
    query = parse_qs(parsed.query, keep_blank_values=True)
    return set(query) == {"id"} and len(query["id"]) == 1 and query["id"][0] in DOCUMENT_IDS


def quarantine_reason(text: str) -> str | None:
    """Require one concrete ingredient block and sequential cooking steps."""
    lines = [line.strip() for line in text.splitlines()]
    material_positions = [index for index, line in enumerate(lines) if MATERIAL.fullmatch(line)]
    method_positions = [index for index, line in enumerate(lines) if METHOD.fullmatch(line)]
    if len(material_positions) > 1 or len(method_positions) > 1:
        return "multiple_recipe_titles"
    if not material_positions or not method_positions:
        return "missing_ingredients" if not material_positions else "missing_steps"
    start, end = material_positions[0], method_positions[0]
    if start >= end:
        return "missing_ingredients"
    primary_end = next((index for index in range(start + 1, end)
                        if SECTION.fullmatch(lines[index])), end)
    ingredients = [line for line in lines[start + 1:primary_end] if line]
    if not any(concrete_primary_ingredient(line) for line in ingredients):
        return "missing_ingredients"
    numbered = []
    for line in lines[end + 1:]:
        match = STEP.fullmatch(line)
        if match:
            numbered.append((int(match.group(1)), match.group(2)))
    if (len(numbered) < 2 or [number for number, _ in numbered] != list(
            range(1, len(numbered) + 1)) or
            sum(bool(ACTION.search(step)) and not NAVIGATION.search(step)
                for _, step in numbered) < 2):
        return "missing_steps"
    return None
