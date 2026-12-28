"""Independent checks of the committed T04 search-seed data."""

import csv
import json
from collections import Counter
from pathlib import Path

CATALOG = Path(__file__).parents[2] / "catalog"


def rows():
    with (CATALOG / "seeds.csv").open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def test_committed_counts_and_challenge_ids_are_self_consistent():
    seeds = rows()
    report = json.loads((CATALOG / "coverage.json").read_text(encoding="utf-8"))
    methods = Counter(seed["method"] for seed in seeds)
    names = Counter(seed["normalized_name"] for seed in seeds)
    assert len(seeds) == report["seed_count"] == 532
    assert len(names) == report["unique_normalized_names"] == 514
    assert sum(count > 1 for count in names.values()) == report["same_name_variant_groups"] == 16
    assert dict(sorted(methods.items())) == report["method_counts"]
    assert set(methods) == {"stir_fry", "stew", "steam", "boil", "roast", "cold_salad", "staple"}
    assert all(73 <= count <= 81 for count in methods.values())
    assert report["fetched_source_count"] == report["valid_recipe_sample_count"] == 0
    assert len({seed["seed_id"] for seed in seeds}) == len(seeds)
    tags = Counter(tag for seed in seeds for tag in seed["challenge_tags"].split(";") if tag)
    assert dict(tags) == report["challenge_counts"]
    for name in ("黄焖鸡", "蒸米饭"):
        actual = {seed["seed_id"]: seed for seed in seeds if seed["name"] == name}
        listed = report["challenge_seeds"][name]
        assert len(actual) == len(listed) == 3
        assert {item["seed_id"] for item in listed} == set(actual)
        assert len({seed["target_equipment"] for seed in actual.values()}) == 3


def test_no_equivalent_versions_remain_in_committed_search_seeds():
    seeds = rows()
    assert [seed["variant"] for seed in seeds if seed["name"] == "奥尔良烤翅"] == ["通用检索"]
    signatures = {
        (seed["normalized_name"], seed["method"], seed["target_equipment"],
         tuple(sorted(seed["main_ingredients"].split(";"))),
         ";".join(sorted(set(seed["challenge_tags"].split(";")) - {"同名版本"})))
        for seed in seeds
    }
    assert len(signatures) == len(seeds), "equivalent search versions remain"


def test_rice_and_water_are_not_counted_as_dried_ingredient_rehydration():
    steam_rice = next(
        seed for seed in rows() if seed["name"] == "蒸米饭" and seed["variant"] == "蒸锅版"
    )
    assert steam_rice["main_ingredients"] == "大米;水"
    assert "泡发" not in steam_rice["challenge_tags"].split(";")
    assert "浸泡" in steam_rice["challenge_tags"].split(";")
