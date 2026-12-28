"""Resolve line-numbered teacher citations against immutable raw source text."""

import hashlib
import json

from .response_schema import success_schema

LINE_PROTOCOL = "line_quote_v1"
LINE_ENDINGS = "\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029"


def line_success_schema(route: str) -> dict:
    schema = success_schema(route)
    schema["$defs"]["EvidenceSpan"] = {
        "type": "object", "additionalProperties": False,
        "properties": {"line": {"type": "integer", "minimum": 1},
                       "quote": {"type": "string", "minLength": 1}},
        "required": ["line", "quote"],
    }
    return schema


def line_schema_json(route: str) -> str:
    """Historical t08-1.2 wrapper; retain byte-identical prompt hashes."""
    return json.dumps({"t07_success": line_success_schema(route)}, ensure_ascii=False,
                      sort_keys=True, separators=(",", ":"))


def line_success_schema_v2(route: str) -> dict:
    """Bare Ollama format schema with quantity/unit guidance."""
    schema = line_success_schema(route)
    if route == "layered":
        ingredient = schema["$defs"]["IngredientExtract"]["properties"]
        ingredient["quantity_raw"]["description"] = (
            "Copy only the source quantity number, Chinese numeral, fraction, or numeric range; "
            "never append its counter or unit. 一条 becomes quantity_raw 一 and unit 条; "
            "3-5g becomes quantity_raw 3-5 and unit g."
        )
        ingredient["unit"]["description"] = (
            "Copy only the source counter or measurement unit, such as 条, 根, 块, g, or ml."
        )
    return schema


def line_success_schema_json_v2(route: str) -> str:
    return json.dumps(line_success_schema_v2(route), ensure_ascii=False,
                      sort_keys=True, separators=(",", ":"))


def line_success_schema_v3(route: str) -> dict:
    """Require evidence arrays on the wire, including empty non-explicit arrays."""
    schema = line_success_schema_v2(route)
    if route == "layered":
        schema["required"].append("servings_evidence")
        for name, field in (("IngredientExtract", "quantity_evidence"),
                            ("StepExtract", "duration_evidence")):
            schema["$defs"][name]["required"].append(field)
            schema["$defs"][name]["properties"][field]["description"] = (
                "Always emit this array. It must contain raw-line evidence when the field "
                "state is explicit; use [] only when the state permits no source citation."
            )
    else:
        claim = schema["$defs"]["FieldClaim"]
        claim["required"].append("evidence")
        claim["properties"]["evidence"]["description"] = (
            "Always emit this array; explicit and unknown claims need source evidence."
        )
    return schema


def line_success_schema_json_v3(route: str) -> str:
    return json.dumps(line_success_schema_v3(route), ensure_ascii=False,
                      sort_keys=True, separators=(",", ":"))


def line_success_schema_v4(route: str) -> dict:
    """Require every state/value/evidence/reason member, with nullable values."""
    schema = line_success_schema_v3(route)
    if route == "layered":
        schema["required"].extend(("servings", "servings_estimate_reason"))
        ingredient = schema["$defs"]["IngredientExtract"]
        ingredient["required"].extend(("quantity_raw", "unit", "estimate_reason"))
        step = schema["$defs"]["StepExtract"]
        step["required"].extend(("duration_seconds", "estimate_reason"))
        step["properties"]["duration_seconds"]["description"] = (
            "Always emit an integer count of seconds for explicit or estimated durations. "
            "15分钟 is 900 seconds. For 2~3分钟 use an estimated value inside that range, "
            "duration_state estimated, and a reason; never label a range endpoint explicit. "
            "Emit null only when duration_state is unknown or missing."
        )
        step["properties"]["estimate_reason"]["description"] = (
            "Always emit null unless duration_state is estimated; then provide a reason."
        )
    else:
        claim = schema["$defs"]["FieldClaim"]
        claim["required"].append("estimate_reason")
    return schema


def line_success_schema_json_v4(route: str) -> str:
    return json.dumps(line_success_schema_v4(route), ensure_ascii=False,
                      sort_keys=True, separators=(",", ":"))


def require_evidence_arrays(value: object, route: str) -> None:
    """Fail before Pydantic's default_factory can hide missing wire evidence."""
    if not isinstance(value, dict):
        raise ValueError("teacher output must be a bare object")

    def check(node: object, field: str, *, source_backed: bool) -> None:
        if not isinstance(node, dict) or field not in node or type(node[field]) is not list:
            raise ValueError(f"required evidence array missing: {field}")
        if source_backed and not node[field]:
            raise ValueError(f"source-backed evidence array empty: {field}")

    if route == "layered":
        check(value, "servings_evidence", source_backed=value.get("servings_state") in {
            "explicit", "unknown"})
        for ingredient in value.get("ingredients", []):
            check(ingredient, "quantity_evidence", source_backed=isinstance(ingredient, dict)
                  and ingredient.get("quantity_state") in {"explicit", "unknown"})
        for step in value.get("steps", []):
            check(step, "duration_evidence", source_backed=isinstance(step, dict)
                  and step.get("duration_state") == "explicit")
    elif route == "direct":
        for claim in value.get("claims", []):
            check(claim, "evidence", source_backed=isinstance(claim, dict)
                  and claim.get("state") in {"explicit", "unknown"})
    else:
        raise ValueError("unsupported teacher route")


def require_coupled_fields(value: object, route: str) -> None:
    """Validate wire presence and state coupling before model defaults can fill gaps."""
    require_evidence_arrays(value, route)

    def fields(node: object, names: tuple[str, ...]) -> dict:
        if not isinstance(node, dict) or any(name not in node for name in names):
            raise ValueError("teacher state/value/evidence/reason fields incomplete")
        return node

    def coupled(node: dict, state_key: str, value_key: str, evidence_key: str,
                reason_key: str) -> None:
        state = node[state_key]
        value = node[value_key]
        evidence = node[evidence_key]
        reason = node[reason_key]
        if state in {"explicit", "estimated"}:
            if (value is None or isinstance(value, str) and not value.strip() or
                    state == "explicit" and not evidence or
                    state == "estimated" and (not isinstance(reason, str) or not reason.strip()) or
                    state == "explicit" and reason is not None):
                raise ValueError("teacher state/value/evidence/reason conflict")
        elif state in {"missing", "unknown"}:
            allowed_unknown_quantity = (state == "unknown" and value_key == "quantity_raw" and
                                        value in {"适量", "少许", "酌量"})
            if ((value is not None and not allowed_unknown_quantity) or reason is not None or
                    state == "missing" and evidence or state == "unknown" and not evidence):
                raise ValueError("teacher state/value/evidence/reason conflict")
        else:
            raise ValueError("unknown teacher source state")

    if route == "layered":
        top = fields(value, ("servings", "servings_state", "servings_evidence",
                             "servings_estimate_reason"))
        coupled(top, "servings_state", "servings", "servings_evidence",
                "servings_estimate_reason")
        for ingredient in value.get("ingredients", []):
            item = fields(ingredient, ("quantity_raw", "unit", "quantity_state",
                                       "quantity_evidence", "estimate_reason"))
            coupled(item, "quantity_state", "quantity_raw", "quantity_evidence",
                    "estimate_reason")
        for step in value.get("steps", []):
            item = fields(step, ("duration_seconds", "duration_state",
                                 "duration_evidence", "estimate_reason"))
            coupled(item, "duration_state", "duration_seconds", "duration_evidence",
                    "estimate_reason")
    else:
        for claim in value.get("claims", []):
            item = fields(claim, ("state", "evidence", "estimate_reason"))
            if (item["state"] == "estimated" and
                    (not isinstance(item["estimate_reason"], str) or
                     not item["estimate_reason"].strip()) or
                    item["state"] != "estimated" and item["estimate_reason"] is not None):
                raise ValueError("teacher claim state/reason conflict")


def numbered_raw_lines(raw: str) -> dict[int, str]:
    # Keep actual line endings for Unicode character-offset reconstruction.
    return {index: line.rstrip(LINE_ENDINGS)
            for index, line in enumerate(raw.splitlines(keepends=True), 1)}


def resolve_line_evidence(value: object, raw: str) -> object:
    """Strictly transform {line,quote} leaves; never guess among repeated quotes."""
    lines = raw.splitlines(keepends=True)
    starts = []
    offset = 0
    for line in lines:
        starts.append(offset)
        offset += len(line)

    def resolve(node: object) -> object:
        if isinstance(node, list):
            return [resolve(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "quote" in node:
            if set(node) != {"line", "quote"}:
                raise ValueError("line evidence must contain only line and quote")
            number, quote = node["line"], node["quote"]
            if (type(number) is not int or not 1 <= number <= len(lines) or
                    not isinstance(quote, str) or not quote.strip() or
                    any(char in quote for char in LINE_ENDINGS)):
                raise ValueError("invalid line evidence")
            line = lines[number - 1].rstrip(LINE_ENDINGS)
            first = line.find(quote)
            if first < 0 or line.find(quote, first + 1) >= 0:
                raise ValueError("line evidence quote absent or ambiguous")
            start = starts[number - 1] + first
            if raw[start:start + len(quote)] != quote:
                raise ValueError("line evidence does not match raw source")
            return {"start": start, "end": start + len(quote), "quote": quote}
        return {key: resolve(item) for key, item in node.items()}

    return resolve(value)


def canonical_answer_hash(answer: str) -> str:
    return hashlib.sha256(answer.encode()).hexdigest()
