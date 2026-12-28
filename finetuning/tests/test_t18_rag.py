"""Self-authored separate retrieval timing; no real approved KB assertion."""

import json

import pytest

import recipe_distillation.t18_rag as rag
from test_t18_benchmark import _fixture


def test_rag_overhead_requires_same_workload_ids_and_never_claims_model_latency(tmp_path,
                                                                                monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    queries = tmp_path / "queries.jsonl"
    queries.write_text(json.dumps({"id": "fixture-1", "text": "青柠豆腐"},
                                  ensure_ascii=False) + "\n")
    monkeypatch.setattr(rag, "load_index", lambda _: ([{"document_id": "approved-fixture"}],
        object(), {"document_count": 1, "catalog_sha256": "catalog",
                   "documents_sha256": "index", "purpose": "experiment",
                   "experiment_eligible": True, "runtime_only": False,
                   "query_count": 100, "source_review_sha256": "a" * 64,
                   "gold_manifest_sha256": "b" * 64}))
    monkeypatch.setattr(rag, "alias_map", lambda _: ({}, "catalog"))
    monkeypatch.setattr(rag, "_hardware", lambda: {"cpu_model": "Toy CPU"})
    report = rag.run_rag(index_dir=tmp_path / "index", catalog=tmp_path / "catalog",
        workload=config.workload, queries_file=queries, output_root=tmp_path / "out",
        version="toy", trials_per_case=2, query_fn=lambda *_: {"results": [
            {"document_id": "approved-fixture"}]})
    assert report["status"] == "SIMULATED"
    assert report["generation_included"] is False
    assert report["summary"]["status"] == "INCOMPLETE"
    assert report["files"]["raw.jsonl"]["count"] == 2
    queries.write_text('{"id":"other","text":"青柠豆腐"}\n')
    with pytest.raises(ValueError, match="do not match"):
        rag.run_rag(index_dir=tmp_path / "index", catalog=tmp_path / "catalog",
            workload=config.workload, queries_file=queries, output_root=tmp_path / "out",
            version="other", trials_per_case=2, query_fn=lambda *_: {"results": []})


def test_rag_overhead_rejects_unreviewed_index(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    queries = tmp_path / "queries.jsonl"
    queries.write_text(json.dumps({"id": "fixture-1", "text": "青柠豆腐"},
                                  ensure_ascii=False) + "\n")
    monkeypatch.setattr(rag, "load_index", lambda _: ([{"document_id": "fixture"}],
        object(), {"document_count": 1, "catalog_sha256": "catalog",
                   "documents_sha256": "index", "purpose": "runtime",
                   "experiment_eligible": False}))
    with pytest.raises(ValueError, match="eligible reviewed"):
        rag.run_rag(index_dir=tmp_path / "index", catalog=tmp_path / "catalog",
            workload=config.workload, queries_file=queries, output_root=tmp_path / "out",
            version="unreviewed", trials_per_case=1)
