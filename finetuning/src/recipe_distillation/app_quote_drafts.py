"""Suggest literal ingredient evidence without assigning reviewer decisions."""

import re

from service.quantities import parse_amount

from .app_teacher import _sha
from .app_teacher_live import _json
from .output_contract import EvidenceSpan, _ingredient_quantity_supported

# Require a lexical boundary or a common cooking verb before the ingredient.
# Quantities in front are accepted only at the start of a list item or clause.
_NAME_START = r"(?:(?<![\w])|(?<=加入)|(?<=放入)|(?<=倒入)|(?<=取))"
_AMOUNT_START = r"(?:^|[，,。\n、；;：:])\s*(?:[-*•]\s*)?(?:取|加入|放入|倒入)?\s*"
_SPACE = r"[^\S\r\n]*"
# Do not present the leading amount of a serving ratio, alternative, or
# parenthetical range as a standalone exact measurement.
_AMOUNT_CONTINUATION = re.compile(
    r"^[^\S\r\n]*(?:[（(][^\S\r\n]*)?(?:[/／]|每|或(?:者)?|至|到|[-－—–~～−])"
)


def _quotes(ingredient: dict, texts: list[str]) -> tuple[str, str]:
    name = ingredient["name"]
    quantity, unit = ingredient.get("quantity", ""), ingredient.get("unit", "")
    if not name or name != name.strip():
        return "", ""
    token = re.escape(name)
    standalone = re.compile(_NAME_START + token + r"(?!\w)")
    literal = next((name for text in texts if standalone.search(text)), "")
    if (not unit or not quantity or parse_amount(quantity, unit)["kind"] != "exact" or
            not re.fullmatch(r"\d+(?:[./．]\d+)?|[零一二三四五六七八九十两半]+", quantity)):
        return literal, ""
    amount = re.escape(quantity) + _SPACE + re.escape(unit)
    after = re.compile(_NAME_START + f"(?P<quote>{token}{_SPACE}[:：]?{_SPACE}{amount})" + r"(?![\w/．])")
    before = re.compile(_AMOUNT_START + f"(?P<quote>{amount}{_SPACE}{token})" + r"(?!\w)")
    for text in texts:
        for pattern in (after, before):
            for match in pattern.finditer(text):
                start, end = match.span("quote")
                if _AMOUNT_CONTINUATION.match(text[end:]):
                    continue
                span = EvidenceSpan(start=start, end=end, quote=text[start:end])
                if _ingredient_quantity_supported(name, quantity, unit, [span], text):
                    return span.quote, span.quote
    return literal, ""


def draft_progress(sheets: list[dict]) -> dict:
    """Build browser-compatible, unsigned progress for newly opened worksheets."""
    records = []
    seen = set()
    for sheet in sheets:
        if (sheet.get("version") != "app-teacher-review-worksheet-1" or
                sheet.get("status") != "UNREVIEWED_TEMPLATE" or sheet.get("training_eligible") is not False or
                not all(re.fullmatch("[a-f0-9]{64}", sheet[key]) for key in ("receipt_sha256", "capture_sha256"))):
            raise ValueError("only unsigned App review worksheets are supported")
        digest = sheet["receipt_sha256"]
        if digest in seen:
            raise ValueError("duplicate receipt in worksheet input")
        seen.add(digest)
        texts = ([item["content"] for item in sheet["verified_materials"]]
                 if "verified_materials" in sheet else [sheet["source"]["text"]])
        candidates = {}
        for index, ingredient in enumerate(sheet["canonical_answer"].get("ingredients", [])):
            name, amount = _quotes(ingredient, texts)
            for key, quote in (("name", name), ("quantity", amount), ("unit", amount)):
                if key in ingredient:
                    candidates[f"ingredients[{index}].{key}"] = (ingredient[key], quote)
        rows = []
        for field in sheet["field_reviews"]:
            path = field["field_path"]
            if any(field.get(key) is not None for key in ("verdict", "evidence_quote", "note")):
                raise ValueError("worksheet already contains review data")
            quote = ""
            if path in candidates:
                value, quote = candidates[path]
                if _sha(_json(value)) != field["value_sha256"] or field["value"] != value:
                    raise ValueError("ingredient claim differs from the canonical answer")
                if field["estimated"]:
                    quote = ""
            rows.append({"field_path": path, "value_sha256": field["value_sha256"],
                         "verdict": "", "note": "", "evidence_quote": quote})
        records.append({"receipt_sha256": digest, "capture_sha256": sheet["capture_sha256"], "rows": rows})
    return {"version": "app-teacher-review-progress-1", "reviewer": "", "records": records}
