"""Independent self-authored checks of the T12 prediction audit consumer."""

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from recipe_distillation.evaluation import evaluate_one
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.source_support import audit_source_support, review_queue

PAIR = json.loads((Path(__file__).resolve().parents[2] / "examples/t07_pair.json").read_text())
MANIFEST_SHA = "f" * 64


def _prediction_and_reviews():
    text = PAIR["source_text"]
    gold = {"request_sha256": "a" * 64,
            "request": {"mode": "extract_text", "text": text},
            "source": None, "strata": ["normal"], "challenge_tags": [],
            "final": {"kind": "recipe", "route": "direct", "output": PAIR["direct"],
                      "metrics": {"ingredient_entities": [], "quantity_units": [],
                                  "durations": [], "critical_edges": []}}}
    row = evaluate_one(gold, text, "direct", lambda *_: {
        "content": json.dumps(PAIR["direct"], ensure_ascii=False)})
    reviews = review_queue({"base_direct": [row]}, dataset_version="fixture",
                           evaluation_manifest_sha256=MANIFEST_SHA)
    for record in reviews:
        record.update(provenance="external_human", reviewer_id="synthetic-format-fixture",
                      reviewed_at="2026-11-19T00:00:00+00:00")
        for decision in record["decisions"]:
            decision.update(verdict="unsupported", explanation="self-authored unsupported fixture")
    return row, reviews


def test_supported_servings_requires_serving_quantity_in_the_cited_span():
    row, reviews = _prediction_and_reviews()
    text = PAIR["source_text"]
    start = text.index("番茄")
    serving = next(item for item in reviews[0]["decisions"] if item["field_path"] == "servings")
    serving.update(verdict="supported", evidence=[{
        "start": start, "end": start + 2, "quote": "番茄"}])
    report = audit_source_support({"base_direct": [row]}, reviews,
                                  dataset_version="fixture",
                                  evaluation_manifest_sha256=MANIFEST_SHA)
    assert not report["complete"]
    assert any(item["code"] == "assertion_review_invalid" for item in report["issues"])


def test_missing_review_keeps_source_support_rate_unavailable():
    row, reviews = _prediction_and_reviews()
    report = audit_source_support({"base_direct": [row]}, reviews[:1],
                                  dataset_version="fixture",
                                  evaluation_manifest_sha256=MANIFEST_SHA)
    assert report["complete"] is False
    assert report["layers"]["raw"]["unsupported_rate"]["display"] == "N/A"


@pytest.mark.parametrize("field", [
    "case_id", "route", "layer", "dataset_version", "evaluation_manifest_sha256",
    "raw_output_sha256", "raw_projection_sha256", "model_source_sha256",
    "used_sources_sha256",
])
def test_review_record_cannot_rebind_to_another_prediction_or_source(field):
    row, reviews = _prediction_and_reviews()
    changed = copy.deepcopy(reviews)
    changed[0][field] = "different"
    report = audit_source_support({"base_direct": [row]}, changed,
                                  dataset_version="fixture",
                                  evaluation_manifest_sha256=MANIFEST_SHA)
    assert report["complete"] is False
    assert report["layers"]["raw"]["unsupported_rate"]["display"] == "N/A"


def test_self_authored_record_format_does_not_authenticate_reviewer_identity():
    row, reviews = _prediction_and_reviews()
    report = audit_source_support({"base_direct": [row]}, reviews,
                                  dataset_version="fixture",
                                  evaluation_manifest_sha256=MANIFEST_SHA)
    assert report["complete"] is True  # Format completeness only; this fixture is not human review.
    assert report["human_identity_authenticated_by_code"] is False


def test_cli_consumes_hashed_evaluation_and_rejects_missing_audit_record(tmp_path):
    row, reviews = _prediction_and_reviews()
    evaluation_dir = tmp_path / "evaluation"
    evaluation_dir.mkdir()
    row_bytes = (json.dumps({key: value for key, value in row.items()
                             if not key.startswith("_")}, ensure_ascii=False) + "\n").encode()
    (evaluation_dir / "base_direct.jsonl").write_bytes(row_bytes)
    manifest_bytes = json.dumps({
        "gold_version": "fixture", "case_count": 1,
        "rules_provenance": rules_provenance(),
        "files": {"base_direct.jsonl": {"count": 1,
                                         "sha256": hashlib.sha256(row_bytes).hexdigest()}},
    }).encode()
    (evaluation_dir / "manifest.json").write_bytes(manifest_bytes)
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    for review in reviews:
        review["evaluation_manifest_sha256"] = manifest_sha
    review_file = tmp_path / "reviews.jsonl"
    command = [sys.executable, "finetuning/scripts/audit_source_support.py",
               "--evaluation-dir", str(evaluation_dir), "--reviews", str(review_file),
               "--require-complete"]
    review_file.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n"
                                   for record in reviews), encoding="utf-8")
    complete = subprocess.run(command, capture_output=True, text=True, check=False)
    assert complete.returncode == 0
    report = json.loads(complete.stdout)
    assert report["complete"] is True
    assert report["human_identity_authenticated_by_code"] is False
    assert report["layers"]["raw"]["asserted_fields"] == len(reviews[0]["decisions"])
    manifest_path = evaluation_dir / "manifest.json"
    for invalid_rule in (None, {**rules_provenance(), "sha256": "0" * 64}):
        invalid_manifest = json.loads(manifest_bytes)
        if invalid_rule is None:
            invalid_manifest.pop("rules_provenance")
        else:
            invalid_manifest["rules_provenance"] = invalid_rule
        manifest_path.write_text(json.dumps(invalid_manifest), encoding="utf-8")
        stale = subprocess.run(command, capture_output=True, text=True, check=False)
        assert stale.returncode == 2
        assert "rules fingerprint is absent or stale" in stale.stderr
    manifest_path.write_bytes(manifest_bytes)
    review_file.write_text(json.dumps(reviews[0], ensure_ascii=False) + "\n", encoding="utf-8")
    incomplete = subprocess.run(command, capture_output=True, text=True, check=False)
    assert incomplete.returncode == 2
    assert "source-support review is incomplete" in incomplete.stderr
    (evaluation_dir / "base_direct.jsonl").write_text("tampered", encoding="utf-8")
    tampered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert tampered.returncode == 2
    assert "evaluation file hash mismatch" in tampered.stderr
