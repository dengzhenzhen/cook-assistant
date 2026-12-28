"""Independent T10 audit counterexamples using self-authored format fixtures."""

import copy
import hashlib
import importlib.util
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

import recipe_distillation.gold_review as gold_module
from recipe_distillation.contract import TaskRequest
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.gold_review import _coverage_summary, _request_hash, audit, freeze

ROOT = Path(__file__).resolve().parents[3]


def self_authored_fixture(tmp_path):
    """Reuse the fixed DEV format example; it is never a real human Gold item."""
    path = ROOT / "finetuning/tests/test_gold_review.py"
    spec = importlib.util.spec_from_file_location("t10_format_fixture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.fixture(tmp_path), module


def synthetic_attempt_fixture(tmp_path):
    """Build linked SQLite rows only; this is not an API request or human review."""
    (database, manifest, clean, records, record), _ = self_authored_fixture(tmp_path)
    record["request_provenance"]["kind"] = "licensed_source"
    with sqlite3.connect(database) as conn:
        conn.execute("UPDATE sources SET license_basis='licensed test source'")
        task_id, encoded = conn.execute(
            "SELECT task_id,payload_json FROM stages WHERE layer='labeled'"
        ).fetchone()
        payload = json.loads(encoded)
        label = payload["label"]
        label.update({
            "provider_mode": "LIVE", "attempt_ids": [1], "route": "direct",
            "model": "synthetic-test-model", "model_revision": "synthetic-revision",
            "prompt_version": "t08-1.0", "prompt_hash": "a" * 64,
            "sampling": {"temperature": 0, "max_tokens": 2048},
            "response_model": "synthetic-response-model",
            "usage": {"input_token_count": 12, "output_token_count": 34},
        })
        conn.execute("UPDATE stages SET payload_json=? WHERE layer='labeled'",
                     (json.dumps(payload, ensure_ascii=False),))
        conn.executescript("""
            CREATE TABLE teacher_attempts (
                id INTEGER PRIMARY KEY, task_id TEXT, transport_mode TEXT,
                source_id TEXT, source_version INTEGER, raw_hash TEXT, clean_hash TEXT,
                route TEXT, model TEXT, revision TEXT, prompt_version TEXT,
                prompt_hash TEXT, sampling_json TEXT, status_code INTEGER,
                error_code TEXT, answer_content TEXT, answer_sha256 TEXT,
                response_model TEXT, usage_json TEXT
            );
        """)
        answer = json.dumps(label["output"], ensure_ascii=False)
        conn.execute("INSERT INTO teacher_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (1, task_id, "LIVE", record["source"]["source_id"],
                      record["source"]["source_version"], record["source"]["raw_hash"],
                      record["source"]["clean_hash"], label["route"], label["model"],
                      label["model_revision"], label["prompt_version"], label["prompt_hash"],
                      json.dumps(label["sampling"]), 200, None, answer,
                      hashlib.sha256(answer.encode()).hexdigest(), label["response_model"],
                      json.dumps({"prompt_tokens": 12, "completion_tokens": 34})))
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    return database, manifest, clean, records


def test_live_flag_without_teacher_attempt_cannot_pass_gold_record_audit(tmp_path):
    (database, manifest, clean, records, record), _ = self_authored_fixture(tmp_path)
    record["request_provenance"]["kind"] = "licensed_source"
    with sqlite3.connect(database) as conn:
        conn.execute("UPDATE sources SET license_basis='licensed test source'")
        row = conn.execute("SELECT payload_json FROM stages WHERE layer='labeled'").fetchone()
        payload = json.loads(row[0])
        payload["label"]["provider_mode"] = "LIVE"
        conn.execute("UPDATE stages SET payload_json=? WHERE layer='labeled'", (json.dumps(payload),))
        assert conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE name='teacher_attempts'"
        ).fetchone()[0] == 0
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    report, checked = audit(database, manifest, clean, records)
    assert report["accepted_records"] == 0
    assert any(issue["code"] == "live_candidate_missing" for issue in checked[0]["issues"])


@pytest.mark.parametrize("field,item", [
    ("critical_edges", "cut->fry"), ("continuous_groups", "hot-group"),
])
def test_key_disagreement_requires_matching_arbitration_code(tmp_path, field, item):
    (database, manifest, clean, records, record), module = self_authored_fixture(tmp_path)
    second = copy.deepcopy(record["reviews"][0])
    second["reviewer_id"] = "format-reviewer-b"
    if field == "critical_edges":
        second[field] = ["beat->fry"]
    else:
        record["reviews"][0][field] = [item]
        second[field] = []
    record["reviews"].append(second)
    record["final"]["resolutions"].append({
        "code": "unrelated", "field_path": f"{field}:{item}", "decision": "noop",
        "explanation": "self-authored unrelated resolution",
        "arbitrator_id": "format-adjudicator", "arbitrated_at": module.ADJUDICATED_AT,
    })
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(database, manifest, clean, records)
    assert any(issue["code"] == "critical_disagreement_unresolved"
               for issue in checked[0]["issues"])


def test_duplicate_records_do_not_inflate_real_gold_count(tmp_path):
    (database, manifest, clean, records, record), _ = self_authored_fixture(tmp_path)
    records.write_text((json.dumps(record, ensure_ascii=False) + "\n") * 300)
    report, checked = audit(database, manifest, clean, records)
    assert report["submitted_records"] == 300
    assert report["accepted_records"] == 0
    assert sum(any(issue["code"] == "duplicate_gold_input" for issue in row["issues"])
               for row in checked) == 299
    assert report["ready_to_freeze"] is False


def test_repeated_reviewer_identity_is_not_independent_second_review(tmp_path):
    (database, manifest, clean, records, record), _ = self_authored_fixture(tmp_path)
    record["reviews"].append(copy.deepcopy(record["reviews"][0]))
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(database, manifest, clean, records)
    assert any(issue["code"] == "duplicate_reviewer" for issue in checked[0]["issues"])
    assert checked[0]["double_reviewed"] is True


def test_double_review_boundary_uses_ceiling_and_distinct_accepted_records():
    checked = [{"issues": [], "strata": ["normal"], "double_reviewed": i < 71}
               for i in range(351)]
    for index, stratum in enumerate(("noisy", "insufficient", "continuous", "unseen_name")):
        checked[index]["strata"].append(stratum)
    accepted, _, double, gaps = _coverage_summary(checked)
    assert len(accepted) == 351 and double == 71 and gaps == []
    checked[70]["double_reviewed"] = False
    assert "double_review_shortfall" in {item["code"] for item in _coverage_summary(checked)[3]}


def test_failed_freeze_writes_no_gold_artifact(tmp_path):
    (database, manifest, clean, records, _), _ = self_authored_fixture(tmp_path)
    output = tmp_path / "gold"
    with pytest.raises(ValueError, match="gold freeze blocked"):
        freeze(database, manifest, clean, records, output, "qa-v1")
    assert not output.exists()


def test_synthetic_linked_attempt_is_only_a_structural_positive(tmp_path):
    database, manifest, clean, records = synthetic_attempt_fixture(tmp_path)
    report, checked = audit(database, manifest, clean, records)
    assert report["accepted_records"] == 1 and checked[0]["issues"] == []
    assert report["actual_human_review_verified"] is False
    assert report["ready_to_freeze"] is False


@pytest.mark.parametrize("column,value", [
    ("transport_mode", None), ("transport_mode", "SIMULATED"),
    ("answer_sha256", "0" * 64), ("usage_json", None),
    ("model", "other-model"), ("revision", "other-revision"),
    ("prompt_hash", "b" * 64), ("sampling_json", "{}"),
    ("response_model", "other-response"), ("source_version", 999),
    ("answer_content", "{}"),
])
def test_linked_attempt_metadata_mismatch_is_rejected(tmp_path, column, value):
    database, manifest, clean, records = synthetic_attempt_fixture(tmp_path)
    with sqlite3.connect(database) as conn:
        conn.execute(f"UPDATE teacher_attempts SET {column}=?", (value,))
    report, checked = audit(database, manifest, clean, records)
    assert report["accepted_records"] == 0
    assert any(issue["code"] == "live_candidate_missing" for issue in checked[0]["issues"])


def test_arbitration_decision_must_match_final_metric_label(tmp_path):
    (database, manifest, clean, records, record), module = self_authored_fixture(tmp_path)
    second = copy.deepcopy(record["reviews"][0])
    second["reviewer_id"] = "format-reviewer-b"
    second["critical_edges"] = ["beat->fry"]
    record["reviews"].append(second)
    record["final"]["resolutions"].append({
        "code": "critical_disagreement", "field_path": "critical_edges:cut->fry",
        "decision": "drop", "explanation": "synthetic decision contradicts final edge label",
        "arbitrator_id": "format-adjudicator", "arbitrated_at": module.ADJUDICATED_AT,
    })
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(database, manifest, clean, records)
    assert any(issue["code"] == "critical_disagreement_unresolved"
               for issue in checked[0]["issues"])


def synthetic_name_only_records(tmp_path):
    """Make a structurally valid 300-line fixture, never evidence of real reviewers."""
    (database, manifest, clean, records, template), _ = self_authored_fixture(tmp_path)
    rows = []
    for index in range(300):
        row = copy.deepcopy(template)
        request = TaskRequest.model_validate({"mode": "retrieve_by_name",
                                              "dish_name": f"synthetic name {index}"})
        row["request"] = request.model_dump(mode="json")
        row["request_sha256"] = _request_hash(request)
        row["request_provenance"] = {
            "kind": "external_user_input", "intake_id": f"synthetic-intake-{index}",
            "recorded_at": "2026-11-18T08:00:00+00:00",
            "declaration": "synthetic format-only QA input",
        }
        row["source"] = None
        row["candidate_task_id"] = None
        row["strata"] = (["normal", "noisy", "insufficient", "continuous", "unseen_name"]
                         if index == 0 else ["insufficient"])
        row["reviews"][0]["critical_edges"] = []
        if index < 60:
            second = copy.deepcopy(row["reviews"][0])
            second["reviewer_id"] = "synthetic-reviewer-b"
            row["reviews"].append(second)
        row["final"].update({
            "kind": "non_success", "route": None, "output": None,
            "expected_status": "insufficient_information",
            "expected_error_code": "source_not_found",
            "insufficient_reason": "synthetic source unavailable for test only",
            "insufficient_evidence": [], "resolutions": [],
            "metrics": {"ingredient_entities": [], "quantity_units": [],
                        "durations": [], "insufficient_source": True,
                        "unsupported_additions": [], "critical_edges": [],
                        "continuous_groups": []},
        })
        rows.append(row)
    records.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    return database, manifest, clean, records


def test_source_free_name_only_cannot_satisfy_recipe_strata(tmp_path):
    database, manifest, clean, records = synthetic_name_only_records(tmp_path)
    report, checked = audit(database, manifest, clean, records)
    assert len(checked) == 300
    assert report["ready_to_freeze"] is False
    assert report["accepted_records"] == 299
    assert "strata_missing" in {gap["code"] for gap in report["gaps"]}


def test_noisy_incomplete_source_can_be_insufficient_and_noisy(tmp_path):
    (database, manifest, clean, records, row), _ = self_authored_fixture(tmp_path)
    text = "西红柿炒蛋哈，鸡蛋俩，番茄一个，搁锅里炒熟。"
    source = SourceInput(
        source_id="qa-noisy-incomplete", family_id="qa-noisy-incomplete",
        url="https://example.org/noisy-incomplete",
        fetched_at=datetime.now(timezone.utc),
        license_basis="licensed QA format fixture", raw_text=text,
    )
    store = DataStore(database)
    version, _ = store.import_source(source)
    store.close()
    request = TaskRequest.model_validate({"mode": "extract_text", "text": text})
    row["request"] = request.model_dump(mode="json")
    row["request_sha256"] = _request_hash(request)
    row["request_provenance"]["kind"] = "licensed_source"
    row["source"] = {"source_id": source.source_id, "source_version": version,
                     "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
                     "clean_hash": None, "family_id": source.family_id,
                     "mode": "extract_text"}
    row["candidate_task_id"] = None
    row["strata"] = ["noisy", "insufficient"]
    row["challenge_tags"] = ["colloquial", "missing_duration"]
    row["reviews"][0]["critical_edges"] = []
    row["final"].update({
        "kind": "non_success", "route": None, "output": None,
        "expected_status": "insufficient_information",
        "expected_error_code": "incomplete_source",
        "insufficient_reason": "No source-supported duration for a schedulable recipe",
        "insufficient_evidence": [{"start": 0, "end": len(text), "quote": text}],
        "resolutions": [],
        "metrics": {"ingredient_entities": [], "quantity_units": [],
                    "durations": [], "insufficient_source": True,
                    "unsupported_additions": [], "critical_edges": [],
                    "continuous_groups": []},
    })
    records.write_text(json.dumps(row, ensure_ascii=False) + "\n")
    report, checked = audit(database, manifest, clean, records)
    assert report["accepted_records"] == 1
    assert checked[0]["issues"] == []


def test_freeze_rejects_review_file_changed_after_successful_audit(tmp_path, monkeypatch):
    database, manifest, clean, records, _ = self_authored_fixture(tmp_path)[0]
    report, _ = audit(database, manifest, clean, records)
    assert report["ready_to_freeze"] is False
    original_audit = gold_module.audit

    def audit_then_change(*args):
        report, checked = original_audit(*args)
        # Synthetic branch isolation only; never a real Gold acceptance.
        report["ready_to_freeze"] = True
        rows = [json.loads(line) for line in records.read_text().splitlines()]
        rows[0]["final"]["expected_status"] = "insufficient_information"
        records.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        return report, checked

    monkeypatch.setattr(gold_module, "audit", audit_then_change)
    with pytest.raises(ValueError, match="review.*changed|audit.*changed"):
        freeze(database, manifest, clean, records, tmp_path / "gold", "synthetic-v1")
    assert not (tmp_path / "gold").exists()


def test_synthetic_freeze_serializer_binds_one_audited_byte_snapshot(tmp_path, monkeypatch):
    """Bypass only readiness to inspect file consistency; this is never Gold data."""
    database, t06_manifest, clean, records, row = self_authored_fixture(tmp_path)[0]
    original_audit = gold_module.audit

    def synthetic_ready(*args):
        report, checked = original_audit(*args)
        report["ready_to_freeze"] = True
        return report, checked

    monkeypatch.setattr(gold_module, "audit", synthetic_ready)
    output = tmp_path / "synthetic-serialization-only"
    manifest = freeze(database, t06_manifest, clean, records, output, "qa-v1")
    target = output / "qa-v1"
    assert manifest["purpose"] == "evaluation_only_no_training_or_rag_answers"
    assert manifest["source_review_sha256"] == hashlib.sha256(records.read_bytes()).hexdigest()
    assert manifest["source_review_sha256"] == manifest["review_records_sha256"]
    gold = json.loads((target / "gold.jsonl").read_text().strip())
    exclusion = json.loads((target / "exclusion.jsonl").read_text().strip())
    assert gold["review_record_sha256"] == hashlib.sha256(json.dumps(
        row, sort_keys=True, ensure_ascii=False,
    ).encode()).hexdigest()
    assert exclusion["request_sha256"] == row["request_sha256"]
    assert exclusion["source_id"] == row["source"]["source_id"]
    assert exclusion["family_id"] == row["source"]["family_id"]
    for name in ("gold.jsonl", "exclusion.jsonl"):
        assert manifest["files"][name]["count"] == 1
        assert manifest["files"][name]["sha256"] == hashlib.sha256((target / name).read_bytes()).hexdigest()
