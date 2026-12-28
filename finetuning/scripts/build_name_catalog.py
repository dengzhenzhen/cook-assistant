"""Build the curated search-seed catalog and its coverage report.

These names are retrieval prompts, never fetched recipes or training examples.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog"
METHODS = ("stir_fry", "stew", "steam", "boil", "roast", "cold_salad", "staple")
METHOD_EQUIPMENT = {
    "stir_fry": "炒锅",
    "stew": "炖锅",
    "steam": "蒸锅",
    "boil": "汤锅",
    "roast": "烤箱",
    "cold_salad": "拌碗",
    "staple": "炒锅",
}
CHALLENGES = ("泡发", "浸泡", "腌制", "预热", "连续热锅", "备料依赖", "同名版本")
FIELDS = (
    "seed_id", "name", "normalized_name", "variant", "aliases", "main_ingredients",
    "method", "region", "target_equipment", "challenge_tags",
)


def normalize_name(name: str) -> str:
    """Normalize lookup keys without treating different dishes as the same dish."""
    value = unicodedata.normalize("NFKC", name).casefold()
    return re.sub(r"[\s·・（）()\-_—]+", "", value)


def split_values(value: str) -> list[str]:
    return list(dict.fromkeys(item.strip() for item in value.split(",") if item.strip()))


def default_equipment(method: str, name: str) -> str:
    if method != "staple":
        return METHOD_EQUIPMENT[method]
    if any(word in name for word in ("粥", "汤", "面", "粉", "馄饨", "饺子")):
        return "汤锅"
    if any(word in name for word in ("饭", "焖饭")) and "炒饭" not in name:
        return "电饭煲"
    return "炒锅"


def build_rows(source: Path, metadata_path: Path) -> list[dict[str, str]]:
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    rows: list[dict[str, str]] = []
    section = None
    for line_number, raw in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            if section not in METHODS:
                raise ValueError(f"line {line_number}: unknown method {section}")
            continue
        parts = [part.strip() for part in line.split("|")]
        if section is None or not 2 <= len(parts) <= 7:
            raise ValueError(f"line {line_number}: expected a method section and 2–7 fields")
        parts += [""] * (7 - len(parts))
        name, ingredients, variant, region, equipment, aliases, tags = parts
        if not name or not split_values(ingredients):
            raise ValueError(f"line {line_number}: missing name or ingredients")
        merged_aliases = split_values(aliases) + metadata["aliases"].get(name, [])
        merged_tags = split_values(tags) + metadata["tags"].get(name, [])
        bad_tags = set(merged_tags) - set(CHALLENGES)
        if bad_tags:
            raise ValueError(f"line {line_number}: unknown tags {bad_tags}")
        key = f"{normalize_name(name)}|{normalize_name(variant)}|{section}"
        rows.append({
            "seed_id": hashlib.sha256(key.encode()).hexdigest()[:12],
            "name": name,
            "normalized_name": normalize_name(name),
            "variant": variant or "通用检索",
            "aliases": ";".join(dict.fromkeys(
                alias for alias in merged_aliases if normalize_name(alias) != normalize_name(name)
            )),
            "main_ingredients": ";".join(split_values(ingredients)),
            "method": section,
            "region": region or metadata["regions"].get(name, "未限定"),
            "target_equipment": equipment or metadata["equipment"].get(name, default_equipment(section, name)),
            "challenge_tags": ";".join(dict.fromkeys(merged_tags)),
        })
    names = {row["name"] for row in rows}
    for field in ("aliases", "regions", "equipment", "tags"):
        unknown = set(metadata[field]) - names
        if unknown:
            raise ValueError(f"metadata {field} has unknown names: {sorted(unknown)}")
    validate_rows(rows)
    return rows


def validate_rows(rows: list[dict[str, str]]) -> None:
    if not 500 <= len(rows) <= 1000:
        raise ValueError(f"expected 500–1000 seeds, got {len(rows)}")
    if {row["method"] for row in rows} != set(METHODS):
        raise ValueError("seven method strata are required")
    identities: set[tuple[str, str, str]] = set()
    lookup_owners: dict[str, str] = {}
    variants: dict[str, set[str]] = defaultdict(set)
    variant_signatures: set[tuple] = set()
    for row in rows:
        identity = (row["normalized_name"], normalize_name(row["variant"]), row["method"])
        if identity in identities:
            raise ValueError(f"duplicate seed variant: {row['name']} / {row['variant']}")
        identities.add(identity)
        variants[row["normalized_name"]].add(row["variant"])
        signature = (
            row["normalized_name"], row["method"],
            tuple(sorted(row["main_ingredients"].split(";"))), row["target_equipment"],
            tuple(sorted(set(row["challenge_tags"].split(";")) - {"", "同名版本"})),
        )
        if signature in variant_signatures:
            raise ValueError(f"equivalent search seed variant: {row['name']} / {row['variant']}")
        variant_signatures.add(signature)
        for label in [row["name"], *filter(None, row["aliases"].split(";"))]:
            key = normalize_name(label)
            owner = lookup_owners.setdefault(key, row["normalized_name"])
            if owner != row["normalized_name"]:
                raise ValueError(f"alias collision: {label} maps to {owner} and {row['name']}")
        if not all(row[field] for field in ("main_ingredients", "region", "target_equipment")):
            raise ValueError(f"incomplete seed: {row['name']}")
    for name in ("黄焖鸡", "蒸米饭"):
        key = normalize_name(name)
        if len(variants[key]) < 2:
            raise ValueError(f"challenge dish needs multiple versions: {name}")


def coverage(rows: list[dict[str, str]]) -> dict:
    method = Counter(row["method"] for row in rows)
    region = Counter(row["region"] for row in rows)
    equipment = Counter(row["target_equipment"] for row in rows)
    tags = Counter(tag for row in rows for tag in filter(None, row["challenge_tags"].split(";")))
    names = Counter(row["normalized_name"] for row in rows)
    return {
        "catalog_version": "1.0",
        "seed_count": len(rows),
        "unique_normalized_names": len(names),
        "same_name_variant_groups": sum(count > 1 for count in names.values()),
        "fetched_source_count": 0,
        "valid_recipe_sample_count": 0,
        "method_counts": dict(sorted(method.items())),
        "region_counts": dict(sorted(region.items())),
        "equipment_counts": dict(sorted(equipment.items())),
        "challenge_counts": {tag: tags[tag] for tag in CHALLENGES},
        "challenge_seeds": {
            name: [
                {"seed_id": row["seed_id"], "variant": row["variant"], "method": row["method"]}
                for row in rows if row["name"] == name
            ] for name in ("黄焖鸡", "蒸米饭")
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify committed outputs match source")
    args = parser.parse_args()
    rows = build_rows(CATALOG / "seeds_source.txt", CATALOG / "name_metadata.json")
    output = CATALOG / "seeds.csv"
    report = CATALOG / "coverage.json"
    from io import StringIO

    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    csv_text = buffer.getvalue()
    json_text = json.dumps(coverage(rows), ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if output.read_text(encoding="utf-8") != csv_text or report.read_text(encoding="utf-8") != json_text:
            raise SystemExit("catalog outputs are stale; run build_name_catalog.py")
    else:
        output.write_text(csv_text, encoding="utf-8")
        report.write_text(json_text, encoding="utf-8")
    print(f"{len(rows)} seeds; {len(set(row['normalized_name'] for row in rows))} unique names")


if __name__ == "__main__":
    main()
