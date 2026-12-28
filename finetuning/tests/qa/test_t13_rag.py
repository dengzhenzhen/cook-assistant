"""Independent T13 retrieval and snapshot counterexamples, using self-authored data."""

import copy
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

import recipe_distillation.rag_index as rag_module
from recipe_distillation.rag_index import (
    IndexConfig,
    _words,
    build_index,
    document_from_review,
    evaluate_queries,
    load_index,
    query,
)
from recipe_distillation.split_pack import alias_map

ROOT = Path(__file__).resolve().parents[2]
PAIR = json.loads((ROOT / "examples/t07_pair.json").read_text())
CATALOG = ROOT / "catalog/seeds.csv"


def synthetic_review(source_id: str) -> dict:
    source_text = PAIR["source_text"]
    return {"request_sha256": hashlib.sha256(source_id.encode()).hexdigest(),
            "source": {"source_id": source_id, "source_version": 1,
                       "family_id": f"family-{source_id}",
                       "raw_hash": hashlib.sha256(source_text.encode()).hexdigest()},
            "final": {"kind": "recipe", "route": "direct",
                      "output": copy.deepcopy(PAIR["direct"])}}


def synthetic_doc(source_id: str, aliases: dict[str, str]) -> dict:
    return document_from_review(synthetic_review(source_id), PAIR["source_text"],
                                IndexConfig(purpose="runtime"), aliases)


def annotation(text: str, cls: str, expected: list[str]) -> dict:
    return {"query": text, "query_class": cls, "expected_document_ids": expected,
            "reviewer_id": "self-authored QA format fixture",
            "reviewed_at": "2026-11-19T00:00:00+00:00"}


def test_chinese_longest_match_alias_rank_ambiguity_and_source_spans():
    aliases, _ = alias_map(CATALOG)
    docs = [synthetic_doc("one", aliases), synthetic_doc("two", aliases)]
    lexicon = {"番茄炒蛋", "番茄", "鸡蛋"}
    assert _words("番茄炒蛋 鸡蛋", lexicon) == ["番茄炒蛋", "鸡蛋"]
    result = query(docs, "西红柿炒鸡蛋", aliases, IndexConfig(purpose="runtime"))
    assert result["ambiguous_exact_name"] is True
    assert len(result["results"]) == 2
    assert all(item["match_type"] == "exact_name_or_alias" for item in result["results"])
    assert all(item["source_version"] == 1 and item["family_id"].startswith("family-")
               for item in result["results"])
    for item in result["results"]:
        span = item["snippet"]
        assert span["text"] == PAIR["source_text"][span["start"]:span["end"]]
    assert query(docs, "月球烤云", aliases, IndexConfig(purpose="runtime"))["results"] == []


def test_unknown_single_han_does_not_swallow_following_ingredient_term():
    assert _words("番茄炒蛋和鸡蛋", {"番茄炒蛋", "鸡蛋"}) == ["番茄炒蛋", "和", "鸡蛋"]


def test_100_query_gate_rejects_mislabeled_empty_positive_targets():
    aliases, _ = alias_map(CATALOG)
    docs = [synthetic_doc("one", aliases), synthetic_doc("two", aliases)]
    annotations = [annotation("西红柿炒鸡蛋", "alias", [docs[0]["document_id"]]),
                   annotation("番茄炒蛋", "same_name", [doc["document_id"] for doc in docs]),
                   annotation("月球烤云", "no_result", [])]
    annotations.extend(annotation(f"自编无结果查询{i}", "ordinary", []) for i in range(97))
    assert len(annotations) == 100
    with pytest.raises(ValueError, match="query annotation target or class"):
        evaluate_queries(docs, annotations, aliases, IndexConfig(purpose="runtime"))


def test_loader_rejects_changed_query_report_in_snapshot(tmp_path, monkeypatch):
    aliases, _ = alias_map(CATALOG)
    rows = [synthetic_review("one"), synthetic_review("two")]
    database = tmp_path / "sources.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE sources (source_id TEXT,version INTEGER,raw_text TEXT,"
                           "url TEXT,content_hash TEXT)")
        for row in rows:
            connection.execute("INSERT INTO sources VALUES (?,?,?,?,?)", (
                row["source"]["source_id"], 1, PAIR["source_text"],
                "https://example.org/self-authored", row["source"]["raw_hash"]))
    reviews = tmp_path / "reviews.jsonl"
    reviews.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    manifest_t06 = tmp_path / "t06.json"
    manifest_t06.write_text("{}")
    clean = tmp_path / "clean.jsonl"
    clean.write_text("")
    monkeypatch.setattr(rag_module, "audit", lambda *_: (
        {"review_records_sha256": hashlib.sha256(reviews.read_bytes()).hexdigest()},
        [{"issues": []} for _ in rows]))  # Only synthetic external-review prerequisite.
    docs = [synthetic_doc("one", aliases), synthetic_doc("two", aliases)]
    annotations = [annotation("西红柿炒鸡蛋", "alias", [docs[0]["document_id"]]),
                   annotation("番茄炒蛋", "same_name", [doc["document_id"] for doc in docs]),
                   annotation("月球烤云", "no_result", [])]
    annotations.extend(annotation(f"自编正例查询{i}", "ordinary", [docs[0]["document_id"]])
                       for i in range(97))
    annotated = tmp_path / "queries.jsonl"
    annotated.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n"
                                 for row in annotations))
    output = tmp_path / "snapshots"
    built = build_index(database, manifest_t06, clean, reviews, CATALOG, output,
                        "self-authored-v1", IndexConfig(purpose="runtime"),
                        query_annotations=annotated)
    directory = output / "self-authored-v1"
    report = directory / "query-report.json"
    assert built["index_version"] == "t13-1.1" and built["query_count"] == 100
    assert built["query_report_sha256"] == hashlib.sha256(report.read_bytes()).hexdigest()
    assert len(load_index(directory)[0]) == 2
    original = report.read_bytes()
    report.write_text(json.dumps({"query_count": 100, "recall_at_3": {"value": 0}}))
    with pytest.raises(ValueError, match="query.*hash|snapshot"):
        load_index(directory)
    report.write_bytes(original)
    manifest = json.loads((directory / "manifest.json").read_text())
    manifest.pop("query_report_sha256")
    (directory / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="query.*hash|snapshot"):
        load_index(directory)
