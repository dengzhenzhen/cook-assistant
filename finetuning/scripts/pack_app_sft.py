"""Offline engineering split of locally collected App receipts, without Gold eligibility."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "src"), str(ROOT.parent / "backend")]
from collect_app_sft import SYSTEM, URL, charge, payload  # noqa: E402
from service.deepseek import AIError, parse_result  # noqa: E402

from recipe_distillation.app_teacher import THINKING_MARKER, _validate_ingredients  # noqa: E402
from recipe_distillation.pilot_training import _file_sha, mask_assistant_answer  # noqa: E402
from recipe_distillation.split_pack import load_pinned_tokenizer  # noqa: E402

FIELDS = "name servings ingredients tasks holds continuous_groups max_holding_seconds estimated_fields".split()
RESOURCES = set(
    "burner wok pot steamer rice_cooker oven microwave air_fryer board knife plate bowl large_bowl".split()
)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate_key")
    return obj


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def projection(answer, name):
    if THINKING_MARKER.search(answer):
        raise ValueError("thinking")
    obj = json.loads(answer, object_pairs_hook=unique)
    if (
        not isinstance(obj, dict)
        or set(obj) - set(FIELDS)
        or not all(obj.get(k) for k in FIELDS[:4])
    ):
        raise ValueError("incomplete_recipe")
    compact(obj)
    _validate_ingredients(obj)
    parse_result(answer, "text")
    if not {c for c in name.casefold() if c.isalnum()}.intersection(obj["name"].casefold()):
        raise ValueError("unrelated_name")
    for item in obj["ingredients"]:
        if type(item.get("quantity")) in (int, float):
            item["quantity"] = str(item["quantity"])
    for task in obj["tasks"]:
        if set(task.get("resources", {})) - RESOURCES:
            raise ValueError("unknown_resource")
        task["recipe_id"] = "recipe"
    if any(h["resource"] not in RESOURCES for h in obj.get("holds", [])):
        raise ValueError("unknown_resource")
    ordered = json.loads(json.dumps(obj, sort_keys=True))
    return compact({k: ordered[k] for k in FIELDS if k in ordered})


SERVING_COUNT = re.compile(
    r"(?:[\d零〇一二三四五六七八九十百两兩半]+\s*(?:个|個|位|名)?\s*(?:人|份|口之家|口家)"
    r"|(?:人数|人數|份数|份數|人份|分量|份量)\s*[:：为是約约]?\s*[\d零〇一二三四五六七八九十百两兩半])"
)


def normalize(answer, text, normalize_optional, app_defaults):
    obj = json.loads(answer, object_pairs_hook=unique)
    changes = {}
    if app_defaults and "servings" in obj and obj["servings"] in (None, "适量"):
        if SERVING_COUNT.search(text):
            raise ValueError("explicit_servings")
        changes["servings"] = obj["servings"]
        obj["servings"] = 2
        fields = obj.setdefault("estimated_fields", [])
        if not isinstance(fields, list):
            raise ValueError("invalid_estimates")
        if "servings" not in fields:
            changes["estimated_fields"] = fields.copy()
            fields.append("servings")
    if normalize_optional and "max_holding_seconds" in obj and obj["max_holding_seconds"] is None:
        changes["max_holding_seconds"] = obj.pop("max_holding_seconds")
    for index, ingredient in enumerate(obj["ingredients"]):
        if app_defaults and "unit" in ingredient and ingredient["unit"] is None:
            changes[f"ingredients.{index}.unit"] = None
            ingredient["unit"] = ""
        if normalize_optional and "note" in ingredient:
            if not isinstance(ingredient["note"], (str, type(None))):
                raise ValueError("invalid_note")
            changes[f"ingredients.{index}.note"] = ingredient.pop("note")
    if not changes:
        raise ValueError("collector_validation")
    return compact(obj), changes


def validate(row, sources, tokenizer, normalize_optional=False, app_defaults=False):
    source = row["source"]
    if source != sources.get(source["source_id"]):
        raise ValueError("source_mismatch")
    body = payload(source["text"])
    if (
        sha(json.dumps(body, ensure_ascii=False)) != row["request_sha256"]
        or row["endpoint"] != URL
        or row["model"] != body["model"]
    ):
        raise ValueError("request_mismatch")
    retry = (
        (normalize_optional or app_defaults)
        and row["status"] == 200
        and row["accepted"] is False
        and str(row["reason"]).startswith("validation: ")
    )
    if not retry and (
        row["status"] != 200 or row["accepted"] is not True or row["reason"] is not None
    ):
        if str(row["reason"]).startswith("validation:"):
            raise ValueError("collector_validation")
        if row["reason"] in ("incomplete", "unknown_usage", "reservation_exceeded", "transport"):
            raise ValueError(row["reason"])
        raise ValueError("collector_rejected")
    response = row["response"]
    if not response["id"] or response["model"] != body["model"] or len(response["choices"]) != 1:
        raise ValueError("provider_identity")
    choice = response["choices"][0]
    if (
        choice["finish_reason"] != "stop"
        or choice["message"]["content"] != row["answer"]
        or choice["message"]["role"] != "assistant"
    ):
        raise ValueError("answer_mismatch")
    cost, known = charge(
        response["usage"],
        datetime.fromisoformat(row["started"]),
        datetime.fromisoformat(row["finished"]),
        row["reserved_micro_cny"],
    )
    if (
        not known
        or row["usage_known"] is not True
        or row["usage"] != response["usage"]
        or cost != row["cost_micro_cny"]
        or cost > row["reserved_micro_cny"]
        or row["usage"]["total_tokens"]
        != row["usage"]["prompt_tokens"] + row["usage"]["completion_tokens"]
        or row["usage"]["completion_tokens"] > body["max_tokens"]
    ):
        raise ValueError("usage_mismatch")
    original, changes = (
        normalize(row["answer"], source["text"], normalize_optional, app_defaults)
        if retry
        else (row["answer"], {})
    )
    answer = projection(original, source["name"])
    messages = body["messages"] + [dict(role="assistant", content=answer)]
    try:
        features = mask_assistant_answer(tokenizer, messages, 4096)
    except ValueError as error:
        raise ValueError("length_or_mask") from error
    return dict(
        messages=messages,
        removed_optional_fields=changes,
        receipt=sha(compact(response)),
        group=source["group"],
        name=source["name"],
        source_url=source["source_url"],
        source_id=source["source_id"],
        mode="extract_text",
        scope="engineering_only",
        tokens=len(features["input_ids"]),
        answer_tokens=features["answer_tokens_with_eos"],
    )


def write_rows(path, rows):
    with path.open("x", encoding="utf8") as file:
        for row in rows:
            file.write(compact(row) + "\n")
    return dict(count=len(rows), sha256=_file_sha(path))


def eligible(args, tokenizer):
    sources = {}
    with args.inputs.open(encoding="utf8") as stream:
        for line in stream:
            source = json.loads(line, object_pairs_hook=unique)
            if source["source_id"] in sources or not all(
                isinstance(source[k], str) and source[k].strip()
                for k in ("source_id", "name", "group", "text", "source_url")
            ):
                raise ValueError("ambiguous or invalid input")
            sources[source["source_id"]] = source
    seen = set()
    rows = []
    reasons = Counter()
    digest = hashlib.sha256()
    with args.records.open("rb") as stream:
        for raw in stream:
            digest.update(raw)
            try:
                row = json.loads(raw, object_pairs_hook=unique)
                item = validate(row, sources, tokenizer, args.normalize_optional, args.app_defaults)
                keys = dict(
                    group=item["group"],
                    source=item["source_id"],
                    url=item["source_url"],
                    text=sha("".join(row["source"]["text"].split())),
                    answer=sha(item["messages"][-1]["content"]),
                    provider=row["response"]["id"],
                )
                duplicate = next((k for k, v in keys.items() if (k, v) in seen), None)
                if duplicate:
                    raise ValueError("duplicate_" + duplicate)
                seen.update(keys.items())
                rows.append(item)
            except AIError:
                reasons["app_validation"] += 1
            except (
                KeyError,
                TypeError,
                AttributeError,
                IndexError,
                RecursionError,
                json.JSONDecodeError,
            ):
                reasons["malformed"] += 1
            except ValueError as exc:
                reasons[str(exc) if str(exc).isidentifier() else "invalid_value"] += 1
    rows.sort(key=lambda x: sha(x["group"]))
    return rows, reasons, digest.hexdigest()


def pack(args, tokenizer, info):
    rows, reasons, records_hash = eligible(args, tokenizer)
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    need = 2000 + args.validation
    report = dict(
        eligible=len(rows),
        normalize_optional=args.normalize_optional,
        app_defaults=args.app_defaults,
        normalized=sum(bool(item["removed_optional_fields"]) for item in rows),
        shortfall=max(0, need - len(rows)),
        rejected=dict(reasons),
        inputs_sha256=_file_sha(args.inputs),
        records_sha256=records_hash,
        system_sha256=sha(SYSTEM),
        tokenizer=info,
        engineering_only=True,
        validation_target=args.validation,
        files={},
    )
    if len(rows) < need:
        splits = {"unpublished.jsonl": rows}
    else:
        splits = {"train.jsonl": rows[:2000], "validation.jsonl": rows[2000:need]}
    for name, items in splits.items():
        report["files"][name] = write_rows(args.output / name, items)
    filename = "report.json" if report["shortfall"] else "manifest.json"
    (args.output / filename).write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8"
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "records", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--validation", type=int, default=16)
    parser.add_argument("--normalize-optional", action="store_true")
    parser.add_argument(
        "--app-defaults",
        action="store_true",
        help="Allow App defaults for null units and unprovided serving counts",
    )
    args = parser.parse_args()
    if args.validation < 8:
        parser.error("validation must be at least 8")
    report = pack(
        args, *load_pinned_tokenizer(ROOT / "models/qwen3-0.6b", ROOT / "environment.json")
    )
    print(json.dumps(report))
    return int(bool(report["shortfall"]))


if __name__ == "__main__":
    sys.exit(main())
