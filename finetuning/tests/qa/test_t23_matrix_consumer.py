"""Independent ordered RAG evidence checks using self-authored source bytes."""

import hashlib

import pytest

from recipe_distillation.t23_matrix import _input, ordered_source_evidence


def _document(source_id, text):
    return {"document_id": source_id, "source_id": source_id, "source_version": "v1",
            "family_id": "family-" + source_id,
            "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
            "snippets": [{"start": 0, "end": len(text), "text": text}]}


def _ref(document):
    return {"role": "terminology_reference", "source_id": document["source_id"],
            "source_version": document["source_version"],
            "family_id": document["family_id"], "raw_hash": document["raw_hash"],
            "start": 0, "end": document["snippets"][0]["end"]}


def test_rag_pair_uses_ordered_actual_chunk_bytes_and_rejects_changed_provenance():
    first, second = _document("one", "切番茄"), _document("two", "打鸡蛋")
    docs = [first, second]
    refs = [_ref(first), _ref(second)]
    row = {"request_id": "source-bound-case", "route": "direct", "mode": "extract_text",
           "request": {"mode": "extract_text", "text": "切番茄、打鸡蛋"},
           "gold": {"kind": "recipe"}, "strata": ["normal"], "challenge_tags": [],
           "routing": {"state": "ready", "model_messages_sha256": "a" * 64},
           "used_sources": refs}
    expected = _input(row, "base_rag", "direct", docs)
    assert [entry["source_id"] for entry in expected["used_sources"]] == ["one", "two"]
    assert [entry["content_sha256"] for entry in expected["used_sources"]] == [
        hashlib.sha256(text.encode()).hexdigest() for text in ("切番茄", "打鸡蛋")]
    assert _input({**row, "used_sources": refs[::-1]}, "base_rag", "direct", docs)[
        "used_sources"] != expected["used_sources"]
    with pytest.raises(ValueError, match="reviewed index"):
        ordered_source_evidence([{**refs[0], "source_version": "v2"}], docs)
    with pytest.raises(ValueError, match="indexed chunk"):
        ordered_source_evidence([{**refs[0], "start": 1}], docs)
    with pytest.raises(ValueError, match="reviewed source chunk hash"):
        ordered_source_evidence(refs, [{**first, "snippets": [{"start": 0, "end": 3,
            "text": "改过的"}]}, second])
