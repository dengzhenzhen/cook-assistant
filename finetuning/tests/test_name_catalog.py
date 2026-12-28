"""Regression checks for the curated T04 search seeds."""

import csv
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_name_catalog.py"
spec = importlib.util.spec_from_file_location("build_name_catalog", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_catalog_has_real_search_targets_and_distinct_challenge_versions():
    rows = module.build_rows(
        ROOT / "catalog" / "seeds_source.txt",
        ROOT / "catalog" / "name_metadata.json",
    )
    assert 500 <= len(rows) <= 1000
    assert set(row["method"] for row in rows) == set(module.METHODS)
    assert all(row["name"] and row["main_ingredients"] and row["target_equipment"] for row in rows)
    for name in ("黄焖鸡", "蒸米饭"):
        variants = [row for row in rows if row["name"] == name]
        assert len(variants) == 3
        assert len(set(row["target_equipment"] for row in variants)) == 3
    assert all("泡发" not in row["challenge_tags"] for row in rows if row["name"] == "蒸米饭")
    assert "浸泡" in next(row for row in rows if row["name"] == "蒸米饭" and row["variant"] == "蒸锅版")["challenge_tags"]
    assert module.normalize_name(" 番茄（炒蛋） ") == module.normalize_name("番茄炒蛋")
    assert module.coverage(rows)["fetched_source_count"] == 0


def test_duplicate_variant_and_alias_collision_are_rejected():
    rows = module.build_rows(
        ROOT / "catalog" / "seeds_source.txt",
        ROOT / "catalog" / "name_metadata.json",
    )
    with pytest.raises(ValueError, match="duplicate seed variant"):
        module.validate_rows([*rows, rows[0].copy()])
    collision = rows[1].copy()
    collision["aliases"] = rows[0]["name"]
    with pytest.raises(ValueError, match="alias collision"):
        module.validate_rows([rows[0], collision, *rows[2:]])
    equivalent = next(row for row in rows if row["name"] == "奥尔良烤翅").copy()
    equivalent["variant"] = "同配方烤箱版"
    equivalent["challenge_tags"] += ";同名版本"
    with pytest.raises(ValueError, match="equivalent search seed variant"):
        module.validate_rows([*rows, equivalent])


def test_committed_csv_matches_curated_source():
    rows = module.build_rows(
        ROOT / "catalog" / "seeds_source.txt",
        ROOT / "catalog" / "name_metadata.json",
    )
    with (ROOT / "catalog" / "seeds.csv").open(encoding="utf-8", newline="") as stream:
        committed = list(csv.DictReader(stream))
    assert committed == rows
