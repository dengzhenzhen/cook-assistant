"""Self-authored T13 index tests; no fixture is an approved real KB record."""

import copy
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

import recipe_distillation.rag_index as module
from recipe_distillation.rag_index import (
    IndexConfig,
    _words,
    build_documents,
    build_index,
    document_from_review,
    evaluate_queries,
    load_index,
    query,
)
from recipe_distillation.split_pack import alias_map

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())
CATALOG = Path(__file__).resolve().parents[1] / "catalog/seeds.csv"


def review(source_id="fixture", version=1, family="fixture-family"):
    text = PAIR["source_text"]
    source = {"source_id": source_id, "source_version": version, "family_id": family,
              "mode": "retrieve_by_name", "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
              "clean_hash": hashlib.sha256(text.encode()).hexdigest()}
    return {"request": {"mode": "retrieve_by_name", "dish_name": "番茄炒蛋"},
            "request_sha256": hashlib.sha256(source_id.encode()).hexdigest(),
            "source": source, "final": {"kind": "recipe", "route": "direct",
                                        "output": copy.deepcopy(PAIR["direct"])}}


def db_with_sources(path, rows):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("CREATE TABLE sources (source_id TEXT,version INTEGER,raw_text TEXT,"
                       "url TEXT,content_hash TEXT)")
    for row in rows:
        text = PAIR["source_text"]
        connection.execute("INSERT INTO sources VALUES (?,?,?,?,?)", (
            row["source"]["source_id"], row["source"]["source_version"], text,
            "https://example.org/self-authored", hashlib.sha256(text.encode()).hexdigest()))
    connection.commit()
    return connection


def test_exact_alias_precedes_bm25_and_same_name_reports_ambiguity():
    aliases, _ = alias_map(CATALOG)
    config = IndexConfig(purpose="runtime")
    first = document_from_review(review("one", family="one"), PAIR["source_text"], config, aliases)
    second = document_from_review(review("two", family="two"), PAIR["source_text"], config, aliases)
    result = query([first, second], "西红柿炒鸡蛋", aliases, config)
    assert [item["match_type"] for item in result["results"]] == [
        "exact_name_or_alias", "exact_name_or_alias"]
    assert result["ambiguous_exact_name"] is True
    assert all(item["snippet"]["text"] == PAIR["source_text"][
        item["snippet"]["start"]:item["snippet"]["end"]] for item in result["results"])
    assert query([first], "月球烤云", aliases, config)["results"] == []


def test_reviewed_recipe_fields_and_gold_family_exclusion(tmp_path):
    aliases, _ = alias_map(CATALOG)
    row = review()
    config = IndexConfig(purpose="experiment")
    connection = db_with_sources(tmp_path / "source.sqlite", [row])
    gold = [{"request": {"mode": "retrieve_by_name", "dish_name": "另一菜"},
             "request_sha256": "a" * 64, "source": row["source"]}]
    exclusion = [{"request_sha256": "a" * 64, "source_id": "fixture", "source_version": 1,
                  "family_id": "fixture-family", "raw_hash": row["source"]["raw_hash"],
                  "clean_hash": row["source"]["clean_hash"]}]
    docs, excluded = build_documents([row], connection, config, aliases, gold, exclusion)
    assert docs == [] and excluded["gold_family_hash_or_near_duplicate"] == 1
    name_only_gold = [{"request": {"mode": "retrieve_by_name", "dish_name": "西红柿炒鸡蛋"},
                       "request_sha256": "b" * 64, "source": None}]
    name_only_exclusion = [{"request_sha256": "b" * 64, "source_id": None,
                            "source_version": None, "family_id": None,
                            "raw_hash": None, "clean_hash": None}]
    docs, excluded = build_documents([row], connection, config, aliases,
                                     name_only_gold, name_only_exclusion)
    assert docs == [] and excluded["gold_equivalent_name_only_query"] == 1
    docs, _ = build_documents([row], connection, IndexConfig(purpose="runtime"), aliases)
    assert len(docs) == 1
    assert docs[0]["ingredients"] and docs[0]["recipe"]["tasks"]
    connection.close()


def test_annotation_gate_and_recall_count_are_explicit():
    aliases, _ = alias_map(CATALOG)
    config = IndexConfig(purpose="runtime")
    doc = document_from_review(review(), PAIR["source_text"], config, aliases)
    annotations = [{"query": "西红柿炒鸡蛋", "query_class": "alias",
                    "expected_document_ids": [doc["document_id"]], "reviewer_id": "fixture",
                    "reviewed_at": "2026-11-19T00:00:00+00:00"},
                   {"query": "月球烤云", "query_class": "no_result",
                    "expected_document_ids": [], "reviewer_id": "fixture",
                    "reviewed_at": "2026-11-19T00:00:00+00:00"}]
    report = evaluate_queries([doc], annotations, aliases, config, require_100=False)
    assert report["recall_at_3"] == {"hits": 1, "expected": 1, "value": 1}
    assert report["no_result_false_hit_count"] == 0
    with pytest.raises(ValueError, match="100 reviewed queries"):
        evaluate_queries([doc], annotations, aliases, config)


def test_unknown_han_does_not_consume_next_known_ingredient():
    assert _words("番茄炒蛋和鸡蛋", {"番茄炒蛋", "鸡蛋"}) == ["番茄炒蛋", "和", "鸡蛋"]


def test_empty_targets_cannot_masquerade_as_positive_100_query_review():
    aliases, _ = alias_map(CATALOG)
    config = IndexConfig(purpose="runtime")
    docs = [document_from_review(review(value, family=value), PAIR["source_text"], config, aliases)
            for value in ("one", "two")]
    at = "2026-11-19T00:00:00+00:00"
    annotations = [{"query": "西红柿炒鸡蛋", "query_class": "alias",
                    "expected_document_ids": [docs[0]["document_id"]],
                    "reviewer_id": "fixture", "reviewed_at": at},
                   {"query": "番茄炒蛋", "query_class": "same_name",
                    "expected_document_ids": [doc["document_id"] for doc in docs],
                    "reviewer_id": "fixture", "reviewed_at": at},
                   {"query": "月球烤云", "query_class": "no_result",
                    "expected_document_ids": [], "reviewer_id": "fixture", "reviewed_at": at}]
    annotations.extend({"query": f"未标注正例{i}", "query_class": "ordinary",
                        "expected_document_ids": [], "reviewer_id": "fixture", "reviewed_at": at}
                       for i in range(97))
    with pytest.raises(ValueError, match="query annotation target or class"):
        evaluate_queries(docs, annotations, aliases, config)


def test_query_report_hash_is_required_and_checked(tmp_path):
    aliases, _ = alias_map(CATALOG)
    doc = document_from_review(review(), PAIR["source_text"], IndexConfig(purpose="runtime"), aliases)
    directory = tmp_path / "snapshot"
    directory.mkdir()
    documents = directory / "documents.jsonl"
    documents.write_text(json.dumps(doc, ensure_ascii=False) + "\n")
    report = directory / "query-report.json"
    report.write_text(json.dumps({"query_count": 100, "recall_at_3": {"value": 1}}))
    manifest = {"index_version": IndexConfig().index_version, "purpose": "experiment",
                "config": IndexConfig(purpose="experiment").model_dump(), "document_count": 1,
                "documents_sha256": hashlib.sha256(documents.read_bytes()).hexdigest(),
                "query_count": 100, "query_report_sha256": hashlib.sha256(report.read_bytes()).hexdigest()}
    (directory / "manifest.json").write_text(json.dumps(manifest))
    assert len(load_index(directory)[0]) == 1
    report.write_text(json.dumps({"query_count": 100, "recall_at_3": {"value": 0}}))
    with pytest.raises(ValueError, match="query report snapshot"):
        load_index(directory)


def test_versioned_runtime_rebuild_removes_stale_source(tmp_path, monkeypatch):
    rows = [review("one", family="one"), review("two", family="two")]
    database = tmp_path / "source.sqlite"
    connection = db_with_sources(database, rows)
    connection.close()
    reviews = tmp_path / "reviews.jsonl"
    t06 = tmp_path / "t06.json"
    clean = tmp_path / "clean.jsonl"
    t06.write_text("{}")
    clean.write_text("")
    config = IndexConfig(purpose="runtime")

    def write_reviews(items):
        reviews.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in items))

    def synthetic_audit(*_):
        return {"review_records_sha256": hashlib.sha256(reviews.read_bytes()).hexdigest()}, [
            {"issues": []} for _ in reviews.read_text().splitlines()]

    monkeypatch.setattr(module, "audit", synthetic_audit)  # External human gate only; SIMULATED.
    write_reviews(rows)
    root = tmp_path / "index"
    first = build_index(database, t06, clean, reviews, CATALOG, root, "v1", config)
    assert first["document_count"] == 2 and first["experiment_eligible"] is False
    write_reviews(rows[:1])
    second = build_index(database, t06, clean, reviews, CATALOG, root, "v2", config)
    assert second["document_count"] == 1
    docs, _, _ = load_index(root / "v2")
    assert {doc["source_id"] for doc in docs} == {"one"}
    assert load_index(root / "v1")[2]["document_count"] == 2
    updated = review("one", version=2, family="one")
    connection = sqlite3.connect(database)
    connection.execute("INSERT INTO sources VALUES (?,?,?,?,?)", (
        "one", 2, PAIR["source_text"], "https://example.org/self-authored",
        hashlib.sha256(PAIR["source_text"].encode()).hexdigest()))
    connection.commit()
    connection.close()
    write_reviews([updated])
    assert build_index(database, t06, clean, reviews, CATALOG, root, "v3", config)[
        "document_count"] == 1
    docs, _, _ = load_index(root / "v3")
    assert {(doc["source_id"], doc["source_version"]) for doc in docs} == {("one", 2)}
    with pytest.raises(FileExistsError):
        build_index(database, t06, clean, reviews, CATALOG, root, "v2", config)
    (root / "v2" / "documents.jsonl").write_text("tampered")
    with pytest.raises(ValueError, match="snapshot hash"):
        load_index(root / "v2")


def test_real_experiment_gate_blocks_without_gold_before_output(tmp_path):
    database = tmp_path / "sources.sqlite"
    database.write_bytes(b"")
    output = tmp_path / "index"
    with pytest.raises(ValueError, match="verified frozen Gold"):
        build_index(database, tmp_path / "t06", tmp_path / "clean", tmp_path / "reviews",
                    CATALOG, output, "attempt", IndexConfig())
    assert not output.exists()
