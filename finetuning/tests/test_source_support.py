"""Self-authored source-support record format tests, never real human evidence."""

import copy
import hashlib
import json
from pathlib import Path

from recipe_distillation.evaluation import evaluate_one
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.output_contract import EvidenceSpan
from recipe_distillation.source_support import (
    AUDIT_VERSION,
    _binding,
    _evidence_supports_claim,
    assertions,
    audit_source_support,
    load_evaluation,
    review_queue,
)

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())
MANIFEST_SHA = "f" * 64


def prediction():
    gold = {"request_sha256": "a" * 64,
            "request": {"mode": "extract_text", "text": PAIR["source_text"]},
            "source": {"source_id": "fixture", "source_version": 1},
            "strata": ["normal"], "challenge_tags": [],
            "final": {"kind": "recipe", "route": "direct", "output": PAIR["direct"],
                      "metrics": {"ingredient_entities": [], "quantity_units": [],
                                  "durations": [], "critical_edges": []}}}
    return evaluate_one(gold, PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps(PAIR["direct"], ensure_ascii=False)})


def review(row, layer, *, dataset="self-authored"):
    claims = assertions(row, layer)
    return {"audit_version": AUDIT_VERSION, "dataset_version": dataset,
            "evaluation_manifest_sha256": MANIFEST_SHA,
            "configuration": "base_direct", "case_id": row["request_id"], "route": "direct",
            "layer": layer, "provenance": "external_human", "reviewer_id": "format-fixture-only",
            "reviewed_at": "2026-11-19T00:00:00+00:00", **_binding(row),
            "decisions": [{"field_path": claim["field_path"],
                           "value_sha256": claim["value_sha256"], "verdict": "unsupported",
                           "explanation": "self-authored format fixture; unsupported",
                           "evidence": []} for claim in claims]}


def test_prediction_bound_actual_assertion_denominator_and_missing_gap():
    row = prediction()
    raw = review(row, "raw")
    final = review(row, "final")
    assert raw["decisions"] and final["decisions"] == []
    complete = audit_source_support({"base_direct": [row]}, [raw, final],
                                    dataset_version="self-authored",
                                    evaluation_manifest_sha256=MANIFEST_SHA)
    assert complete["complete"] is True
    assert complete["layers"]["raw"]["asserted_fields"] == len(raw["decisions"])
    assert complete["layers"]["raw"]["unsupported_rate"]["value"] == 1
    assert complete["layers"]["final"]["unsupported_rate"]["display"] == "N/A"
    assert complete["slices"]["input_class"]["noisy"]["raw"]["unsupported_rate"]["display"] == "N/A"
    missing = audit_source_support({"base_direct": [row]}, [raw],
                                   dataset_version="self-authored",
                                   evaluation_manifest_sha256=MANIFEST_SHA)
    assert not missing["complete"]
    assert missing["layers"]["raw"]["unsupported_rate"]["display"] == "N/A"


def test_supported_span_checks_ingredient_owner_and_stale_prediction_binding():
    row = prediction()
    raw = review(row, "raw")
    final = review(row, "final")
    quantity = next(item for item in raw["decisions"] if item["field_path"] == "ingredients[0].quantity")
    source = PAIR["source_text"]
    start = source.index("鸡蛋2个")
    quantity.update(verdict="supported", explanation="chicken quantity cited in source",
                    evidence=[{"start": start, "end": start + 4, "quote": "鸡蛋2个"}])
    report = audit_source_support({"base_direct": [row]}, [raw, final],
                                  dataset_version="self-authored",
                                  evaluation_manifest_sha256=MANIFEST_SHA)
    assert report["complete"] and report["layers"]["raw"]["supported_fields"] == 1
    wrong = copy.deepcopy(raw)
    wrong_span = source.index("番茄1个")
    wrong["decisions"] = copy.deepcopy(raw["decisions"])
    next(item for item in wrong["decisions"] if item["field_path"] == "ingredients[0].quantity")[
        "evidence"] = [{"start": wrong_span, "end": wrong_span + 4, "quote": "番茄1个"}]
    invalid = audit_source_support({"base_direct": [row]}, [wrong, final],
                                   dataset_version="self-authored",
                                   evaluation_manifest_sha256=MANIFEST_SHA)
    assert not invalid["complete"] and invalid["issues"][0]["code"] == "assertion_review_invalid"
    stale = copy.deepcopy(raw)
    stale["raw_output_sha256"] = "0" * 64
    invalid = audit_source_support({"base_direct": [row]}, [stale, final],
                                   dataset_version="self-authored",
                                   evaluation_manifest_sha256=MANIFEST_SHA)
    assert not invalid["complete"] and invalid["issues"][0]["code"] == "prediction_or_source_hash_mismatch"
    stale_rules = copy.deepcopy(row)
    stale_rules.pop("rules_sha256")
    invalid = audit_source_support({"base_direct": [stale_rules]}, [raw, final],
                                   dataset_version="self-authored",
                                   evaluation_manifest_sha256=MANIFEST_SHA)
    assert not invalid["complete"] and invalid["issues"][0]["code"] == "prediction_or_source_hash_mismatch"


def test_supported_servings_and_relations_require_claim_specific_evidence():
    source = "2人份。先备菜，再用1口炒锅炒菜，随后装盘；炒菜后立即装盘，间隔1分钟。"

    def cited(quote):
        start = source.index(quote)
        return [EvidenceSpan(start=start, end=start + len(quote), quote=quote)]

    row = {"source_text": source}
    assert _evidence_supports_claim(row, "raw", {"field_path": "servings", "value": 2},
                                    cited("2人份"))
    assert not _evidence_supports_claim(row, "raw", {"field_path": "servings", "value": 2},
                                        cited("炒菜"))
    hold = {"field_path": "holds[0]", "value": {"resource": "wok", "quantity": 1,
            "start_task": "炒菜", "end_task": "装盘"}}
    assert not _evidence_supports_claim(row, "raw", hold, cited("先备菜"))
    group = {"field_path": "continuous_groups[0]", "value": {
        "tasks": ["炒菜", "装盘"], "max_gap_seconds": 60}}
    assert not _evidence_supports_claim(row, "raw", group, cited("立即装盘"))
    assert _evidence_supports_claim(row, "raw", group, cited("炒菜后立即装盘，间隔1分钟"))


def test_missing_claims_raw_still_lists_source_support_assertions():
    row = prediction()
    raw = copy.deepcopy(row["raw_object"])
    raw.pop("claims")
    gold = {"request_sha256": "b" * 64,
            "request": {"mode": "extract_text", "text": PAIR["source_text"]},
            "source": None, "strata": ["normal"], "challenge_tags": [], "final": row["gold"]}
    invalid = evaluate_one(gold, PAIR["source_text"], "direct", lambda *_: {
        "content": json.dumps(raw, ensure_ascii=False)})
    assert invalid["raw_schema_valid"] is False
    assert "ingredients[0].quantity" in {item["field_path"] for item in assertions(invalid, "raw")}


def test_evaluation_snapshot_hash_is_checked_before_audit(tmp_path):
    row = prediction()
    directory = tmp_path / "evaluation"
    directory.mkdir()
    content = json.dumps({key: value for key, value in row.items() if not key.startswith("_")},
                         ensure_ascii=False) + "\n"
    (directory / "direct.jsonl").write_text(content)
    (directory / "manifest.json").write_text(json.dumps({"case_count": 1,
        "rules_provenance": rules_provenance(), "files": {
        "direct.jsonl": {"count": 1, "sha256": hashlib.sha256(content.encode()).hexdigest()}}}))
    assert len(load_evaluation(directory)["direct"]) == 1
    manifest = json.loads((directory / "manifest.json").read_text())
    manifest.pop("rules_provenance")
    (directory / "manifest.json").write_text(json.dumps(manifest))
    try:
        load_evaluation(directory)
    except ValueError as error:
        assert "rules fingerprint" in str(error)
    else:
        raise AssertionError("old evaluation without rules fingerprint must fail")
    manifest["rules_provenance"] = rules_provenance()
    (directory / "manifest.json").write_text(json.dumps(manifest))
    (directory / "direct.jsonl").write_text("tampered")
    try:
        load_evaluation(directory)
    except ValueError as error:
        assert "hash mismatch" in str(error)
    else:
        raise AssertionError("tampered evaluation must fail")


def test_exported_queue_is_unsigned_and_cannot_count_as_real_review():
    row = prediction()
    queue = review_queue({"base_direct": [row]}, dataset_version="self-authored",
                         evaluation_manifest_sha256=MANIFEST_SHA)
    assert len(queue) == 2
    assert queue[0]["provenance"] == "UNREVIEWED_TEMPLATE"
    assert queue[0]["decisions"] and queue[0]["reviewer_id"] is None
    report = audit_source_support({"base_direct": [row]}, queue,
                                  dataset_version="self-authored",
                                  evaluation_manifest_sha256=MANIFEST_SHA)
    assert not report["complete"] and report["layers"]["raw"]["unsupported_rate"]["display"] == "N/A"


def test_program_defaults_are_excluded_and_estimate_needs_authorization():
    row = prediction()
    row["final_recipe"] = copy.deepcopy(PAIR["expected_recipe"])
    row["final_result"]["program_default_fields"] = [
        "recipe.servings", "recipe.tasks[0].duration_seconds"]
    final_paths = {item["field_path"] for item in assertions(row, "final")}
    assert "servings" not in final_paths and "tasks[0].duration_seconds" not in final_paths
    assert "ingredients[0].name" in final_paths
    row["raw_recipe"]["estimated_fields"].append("ingredients[0].quantity")
    raw = review(row, "raw")
    final = review(row, "final")
    decision = next(item for item in raw["decisions"] if item["field_path"] == "ingredients[0].quantity")
    decision["verdict"] = "authorized_estimate"
    decision["authorization"] = "external Gold reviewer permits this estimate"
    accepted = audit_source_support({"base_direct": [row]}, [raw, final],
                                    dataset_version="self-authored",
                                    evaluation_manifest_sha256=MANIFEST_SHA)
    assert accepted["complete"] and accepted["layers"]["raw"]["authorized_estimates"] == 1
    decision.pop("authorization")
    rejected = audit_source_support({"base_direct": [row]}, [raw, final],
                                    dataset_version="self-authored",
                                    evaluation_manifest_sha256=MANIFEST_SHA)
    assert not rejected["complete"]


def test_duration_support_checks_full_source_around_a_clipped_range():
    claim = {"field_path": "tasks[0].duration_seconds", "value": 120}
    recipe = {"tasks": [{"name": "焖煮", "duration_seconds": 120}]}
    source = "焖煮1至2分钟"
    spans = [EvidenceSpan(start=0, end=2, quote="焖煮"), EvidenceSpan(start=4, end=7, quote="2分钟")]
    assert not _evidence_supports_claim({"raw_recipe": recipe, "source_text": source}, "raw", claim, spans)
    exact = "焖煮2分钟"
    assert _evidence_supports_claim({"raw_recipe": recipe, "source_text": exact}, "raw", claim,
                                    [EvidenceSpan(start=0, end=len(exact), quote=exact)])
