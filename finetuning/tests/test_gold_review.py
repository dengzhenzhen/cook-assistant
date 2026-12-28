import copy
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

import recipe_distillation.gold_review as gold_module
from recipe_distillation.contract import TaskMode, TaskRequest
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.gold_review import (
    ReviewRecord,
    _coverage_summary,
    _request_hash,
    audit,
    freeze,
)
from recipe_distillation.output_contract import DirectOutput, convert_direct

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())
REVIEWED_AT = "2026-11-18T08:00:00+00:00"
ADJUDICATED_AT = "2026-11-18T09:00:00+00:00"


def metric(path, value, evidence):
    return {"field_path": path, "state": "explicit", "normalized_value": str(value),
            "evidence": evidence, "explanation": "self-authored format test"}


def fixture(tmp_path):
    text = PAIR["source_text"]
    digest = hashlib.sha256(text.encode()).hexdigest()
    db_path = tmp_path / "source.sqlite"
    db = DataStore(db_path)
    source = SourceInput(source_id="self-authored", family_id="original-family",
                         url="https://example.org/self-authored", fetched_at=datetime.now(timezone.utc),
                         license_basis="self-authored test fixture", raw_text=text)
    version, _ = db.import_source(source)
    task = db.create_task(source.source_id, version, TaskMode.RETRIEVE_BY_NAME, "t08-format-fixture")
    assert db.claim_stage(task, "clean")
    db.complete_stage(task, "clean", {"text": text})
    assert db.claim_stage(task, "labeled")
    output = copy.deepcopy(PAIR["direct"])
    recipe = convert_direct(text, DirectOutput.model_validate(output))
    candidate = {"candidate_version": "t08-1.0", "provider_mode": "SIMULATED",
                 "source_id": source.source_id, "source_version": version,
                 "raw_hash": digest, "clean_hash": digest, "output": output,
                 "converted_recipe": recipe.model_dump(mode="json")}
    db.complete_stage(task, "labeled", {"label": candidate, "teacher_model": "fixture",
                                        "prompt_version": "fixture", "evidence": [],
                                        "estimated_fields": []})
    db.close()
    clean_file = tmp_path / "clean.jsonl"
    clean_file.write_text(json.dumps({"source_id": source.source_id,
                                      "source_version": version, "family_id": "t06-family",
                                      "clean_hash": digest, "clean_text": text}, ensure_ascii=False) + "\n")
    t06_manifest = tmp_path / "manifest.json"
    t06_manifest.write_text(json.dumps({"version": "self-authored-t06",
                                        "files": {"clean.jsonl": {"count": 1,
                                            "sha256": hashlib.sha256(clean_file.read_bytes()).hexdigest()}}}))
    claims = {item["path"]: item for item in output["claims"]}
    metrics = {"ingredient_entities": [], "quantity_units": [], "durations": [],
               "insufficient_source": False, "unsupported_additions": [],
               "critical_edges": [], "continuous_groups": []}
    for index, ingredient in enumerate(output["recipe"]["ingredients"]):
        path = f"ingredients[{index}].name"
        metrics["ingredient_entities"].append(metric(path, ingredient["name"], claims[path]["evidence"]))
        path = f"ingredients[{index}].quantity"
        metrics["quantity_units"].append(metric(path, ingredient["quantity"] + ingredient["unit"],
                                                claims[path]["evidence"]))
    for index, step in enumerate(output["recipe"]["tasks"]):
        path = f"tasks[{index}].duration_seconds"
        metrics["durations"].append(metric(path, step["duration_seconds"], claims[path]["evidence"]))
        for dep_index, dep in enumerate(step.get("dependencies", [])):
            path = f"tasks[{index}].dependencies[{dep_index}]"
            metrics["critical_edges"].append(metric(path, dep + "->" + step["id"],
                                                    claims[path]["evidence"]))
    request = TaskRequest.model_validate({"mode": "extract_text", "text": text})
    record = {"review_version": "t10-1.0",
              "request": request.model_dump(mode="json"), "request_sha256": _request_hash(request),
              "request_provenance": {"kind": "self_authored_fixture", "intake_id": "fixture-1",
                                     "recorded_at": REVIEWED_AT,
                                     "declaration": "self-authored format fixture"},
              "source": {"source_id": source.source_id, "source_version": version,
                         "raw_hash": digest, "clean_hash": digest, "family_id": "t06-family",
                         "mode": TaskMode.RETRIEVE_BY_NAME.value},
              "candidate_task_id": task, "strata": ["normal"], "challenge_tags": [],
              "reviews": [{"reviewer_id": "format-reviewer-a", "reviewed_at": REVIEWED_AT,
                           "independent": True, "decision": "approved", "field_errors": [],
                           "critical_edges": ["cut->fry", "beat->fry"],
                           "continuous_groups": []}],
              "final": {"decision": "approved", "adjudicator_id": "format-adjudicator",
                        "adjudicated_at": ADJUDICATED_AT, "kind": "recipe", "route": "direct",
                        "expected_status": "success", "expected_error_code": None,
                        "output": output, "resolutions": [
                            {"code": "dependency_relation_uncertain", "field_path":
                             f"tasks[2].dependencies[{index}]", "decision": "retain",
                             "explanation": "format fixture explicitly resolves this ambiguity",
                             "arbitrator_id": "format-adjudicator",
                             "arbitrated_at": ADJUDICATED_AT} for index in (0, 1)],
                        "metrics": metrics}}
    records_file = tmp_path / "reviews.jsonl"
    records_file.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    return db_path, t06_manifest, clean_file, records_file, record


def test_self_authored_simulated_review_cannot_be_frozen(tmp_path):
    db, manifest, clean, records, _ = fixture(tmp_path)
    report, checked = audit(db, manifest, clean, records)
    assert report["accepted_records"] == 0
    assert report["ready_to_freeze"] is False
    assert {issue["code"] for issue in checked[0]["issues"]} == {
        "simulated_or_mismatched_candidate", "self_authored_fixture"}
    target = tmp_path / "gold"
    with pytest.raises(ValueError, match="gold freeze blocked"):
        freeze(db, manifest, clean, records, target, "fixture-v1")
    assert not target.exists()


def test_record_schema_requires_timezone_and_metric_evidence(tmp_path):
    *_, record = fixture(tmp_path)
    ReviewRecord.model_validate(record)
    invalid = copy.deepcopy(record)
    invalid["reviews"][0]["reviewed_at"] = "2026-11-18T08:00:00"
    with pytest.raises(ValueError, match="timezone"):
        ReviewRecord.model_validate(invalid)
    invalid = copy.deepcopy(record)
    invalid["final"]["metrics"]["quantity_units"][0]["evidence"] = []
    with pytest.raises(ValueError, match="evidence"):
        ReviewRecord.model_validate(invalid)


def test_critical_disagreement_requires_explicit_arbitration(tmp_path):
    db, manifest, clean, records, record = fixture(tmp_path)
    second = copy.deepcopy(record["reviews"][0])
    second["reviewer_id"] = "format-reviewer-b"
    second["critical_edges"] = ["beat->fry"]
    record["reviews"].append(second)
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(db, manifest, clean, records)
    assert any(item["code"] == "critical_disagreement_unresolved" for item in checked[0]["issues"])
    record["final"]["resolutions"].append({"code": "critical_disagreement",
        "field_path": "critical_edges:cut->fry", "decision": "retain",
        "explanation": "format fixture resolves reviewer disagreement",
        "arbitrator_id": "format-adjudicator", "arbitrated_at": ADJUDICATED_AT})
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(db, manifest, clean, records)
    assert not any(item["code"] == "critical_disagreement_unresolved" for item in checked[0]["issues"])


def test_source_hash_and_family_are_checked_against_t06(tmp_path):
    db, manifest, clean, records, record = fixture(tmp_path)
    record["source"]["family_id"] = "wrong-family"
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(db, manifest, clean, records)
    assert any(item["code"] == "source_provenance_mismatch" for item in checked[0]["issues"])


def test_zero_reviews_reports_real_gold_gap(tmp_path):
    db, manifest, clean, records, _ = fixture(tmp_path)
    records.write_text("")
    report, checked = audit(db, manifest, clean, records)
    assert checked == [] and report["accepted_records"] == 0
    assert any(item["code"] == "gold_size_out_of_range" for item in report["gaps"])
    assert report["ready_to_freeze"] is False


def test_freeze_threshold_is_300_and_ceil_twenty_percent():
    checked = [{"issues": [], "strata": ["normal"], "double_reviewed": index < 60}
               for index in range(300)]
    for index, stratum in enumerate(("noisy", "insufficient", "continuous", "unseen_name")):
        checked[index]["strata"].append(stratum)
    accepted, _, double, gaps = _coverage_summary(checked)
    assert len(accepted) == 300 and double == 60 and gaps == []
    checked[59]["double_reviewed"] = False
    assert "double_review_shortfall" in {item["code"] for item in _coverage_summary(checked)[3]}
    checked.pop()
    assert "gold_size_out_of_range" in {item["code"] for item in _coverage_summary(checked)[3]}


@pytest.mark.parametrize("case,text,status,code", [
    ("missing_duration", "番茄炒蛋：鸡蛋2个，番茄1个，放锅里炒熟。",
     "insufficient_information", "incomplete_source"),
    ("not_a_recipe", "今天的天气很好，下午去公园散步。",
     "insufficient_information", "not_a_recipe"),
    ("mixed_recipes", "番茄炒蛋：鸡蛋2个炒2分钟。红烧茄子：茄子1根炖10分钟。",
     "needs_human_review", "multiple_recipes"),
])
def test_source_backed_non_success_needs_no_fabricated_recipe(tmp_path, case, text, status, code):
    db_path, manifest, clean, records, record = fixture(tmp_path)
    db = DataStore(db_path)
    source = SourceInput(source_id=case, family_id=f"{case}-family",
                         url=f"https://example.org/{case}", fetched_at=datetime.now(timezone.utc),
                         license_basis="self-authored test fixture", raw_text=text)
    version, _ = db.import_source(source)
    db.close()
    request = TaskRequest.model_validate({"mode": "extract_text", "text": text})
    record["request"] = request.model_dump(mode="json")
    record["request_sha256"] = _request_hash(request)
    record["source"] = {"source_id": case, "source_version": version,
                        "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
                        "clean_hash": None, "family_id": f"{case}-family", "mode": "extract_text"}
    record["candidate_task_id"] = None
    record["strata"] = (["insufficient"] if status == "insufficient_information" else ["noisy"])
    record["challenge_tags"] = ["multiple_recipes"] if code == "multiple_recipes" else []
    record["final"].update({"kind": "non_success", "route": None, "output": None,
                            "expected_status": status, "expected_error_code": code,
                            "insufficient_reason": "self-authored non-success format case",
                            "insufficient_evidence": [{"start": 0, "end": len(text), "quote": text}],
                            "resolutions": [],
                            "metrics": {"ingredient_entities": [], "quantity_units": [],
                                        "durations": [], "insufficient_source":
                                        status == "insufficient_information",
                                        "unsupported_additions": [], "critical_edges": [],
                                        "continuous_groups": []}})
    record["reviews"][0]["critical_edges"] = []
    ReviewRecord.model_validate(record)
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(db_path, manifest, clean, records)
    codes = {item["code"] for item in checked[0]["issues"]}
    assert codes == {"self_authored_fixture"}


def test_noisy_incomplete_source_remains_valid_t01_class(tmp_path):
    db_path, manifest, clean, records, record = fixture(tmp_path)
    record["strata"] = ["noisy", "insufficient"]
    text = "番茄炒蛋 鸡蛋2个 放锅里炒熟"
    db = DataStore(db_path)
    source = SourceInput(source_id="noisy-incomplete", family_id="noisy-family",
                         url="https://example.org/noisy-incomplete",
                         fetched_at=datetime.now(timezone.utc),
                         license_basis="self-authored test fixture", raw_text=text)
    version, _ = db.import_source(source)
    db.close()
    request = TaskRequest.model_validate({"mode": "extract_text", "text": text})
    record["request"] = request.model_dump(mode="json")
    record["request_sha256"] = _request_hash(request)
    record["source"] = {"source_id": source.source_id, "source_version": version,
                        "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
                        "clean_hash": None, "family_id": source.family_id, "mode": "extract_text"}
    record["candidate_task_id"] = None
    record["reviews"][0]["critical_edges"] = []
    record["final"].update({"kind": "non_success", "route": None, "output": None,
                            "expected_status": "insufficient_information",
                            "expected_error_code": "incomplete_source",
                            "insufficient_reason": "no source-supported cooking duration",
                            "insufficient_evidence": [{"start": 0, "end": len(text), "quote": text}],
                            "resolutions": [], "metrics": {"ingredient_entities": [],
                                "quantity_units": [], "durations": [], "insufficient_source": True,
                                "unsupported_additions": [], "critical_edges": [],
                                "continuous_groups": []}})
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(db_path, manifest, clean, records)
    assert {item["code"] for item in checked[0]["issues"]} == {"self_authored_fixture"}


def test_name_only_source_not_found_has_request_hash_without_recipe(tmp_path):
    db_path, manifest, clean, records, record = fixture(tmp_path)
    request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": "不存在的菜"})
    record["request"] = request.model_dump(mode="json")
    record["request_sha256"] = _request_hash(request)
    record["request_provenance"] = {"kind": "external_user_input", "intake_id": "format-intake",
                                    "recorded_at": REVIEWED_AT,
                                    "declaration": "format-only external intake declaration"}
    record["source"] = None
    record["candidate_task_id"] = None
    record["strata"] = ["insufficient", "unseen_name"]
    record["final"].update({"kind": "non_success", "route": None, "output": None,
                            "expected_status": "insufficient_information",
                            "expected_error_code": "source_not_found",
                            "insufficient_reason": "no full source found for named recipe",
                            "insufficient_evidence": [], "resolutions": [],
                            "metrics": {"ingredient_entities": [], "quantity_units": [],
                                        "durations": [], "insufficient_source": True,
                                        "unsupported_additions": [], "critical_edges": [],
                                        "continuous_groups": []}})
    record["reviews"][0]["critical_edges"] = []
    ReviewRecord.model_validate(record)
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    report, checked = audit(db_path, manifest, clean, records)
    assert checked[0]["issues"] == []
    assert report["accepted_records"] == 1 and report["ready_to_freeze"] is False


def test_name_only_cannot_claim_normal_noisy_or_continuous_coverage(tmp_path):
    db_path, manifest, clean, records, record = fixture(tmp_path)
    request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": "格式测试菜"})
    record["request"] = request.model_dump(mode="json")
    record["request_sha256"] = _request_hash(request)
    record["request_provenance"]["kind"] = "external_user_input"
    record["source"] = None
    record["candidate_task_id"] = None
    record["strata"] = ["normal", "noisy", "insufficient", "continuous", "unseen_name"]
    record["reviews"][0]["critical_edges"] = []
    record["final"].update({"kind": "non_success", "route": None, "output": None,
                            "expected_status": "insufficient_information",
                            "expected_error_code": "source_not_found",
                            "insufficient_reason": "no complete source exists for this name",
                            "resolutions": [], "metrics": {"ingredient_entities": [],
                                "quantity_units": [], "durations": [], "insufficient_source": True,
                                "unsupported_additions": [], "critical_edges": [],
                                "continuous_groups": []}})
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    report, checked = audit(db_path, manifest, clean, records)
    assert report["ready_to_freeze"] is False
    assert any(issue["code"] == "stratum_inapplicable" for issue in checked[0]["issues"])
    assert "strata_missing" in {gap["code"] for gap in report["gaps"]}


def test_name_only_cannot_be_marked_success_or_use_self_authored_origin(tmp_path):
    *_, record = fixture(tmp_path)
    request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": "菜"})
    record["request"] = request.model_dump(mode="json")
    record["request_sha256"] = _request_hash(request)
    record["source"] = None
    record["candidate_task_id"] = None
    with pytest.raises(ValueError, match="source-free gold"):
        ReviewRecord.model_validate(record)


def test_live_flag_without_live_teacher_attempt_is_rejected(tmp_path):
    database, manifest, clean, records, record = fixture(tmp_path)
    record["request_provenance"]["kind"] = "licensed_source"
    with sqlite3.connect(database) as conn:
        conn.execute("UPDATE sources SET license_basis='licensed fixture source'")
        payload = json.loads(conn.execute(
            "SELECT payload_json FROM stages WHERE layer='labeled'",
        ).fetchone()[0])
        payload["label"]["provider_mode"] = "LIVE"
        conn.execute("UPDATE stages SET payload_json=? WHERE layer='labeled'", (json.dumps(payload),))
        assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name='teacher_attempts'").fetchone()[0] == 0
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    report, checked = audit(database, manifest, clean, records)
    assert report["accepted_records"] == 0
    assert any(item["code"] == "live_candidate_missing" for item in checked[0]["issues"])


@pytest.mark.parametrize("field,item", [
    ("critical_edges", "cut->fry"), ("continuous_groups", "hot-group"),
])
def test_unrelated_resolution_cannot_close_critical_disagreement(tmp_path, field, item):
    database, manifest, clean, records, record = fixture(tmp_path)
    second = copy.deepcopy(record["reviews"][0])
    second["reviewer_id"] = "format-reviewer-b"
    if field == "critical_edges":
        second[field] = ["beat->fry"]
    else:
        record["reviews"][0][field] = [item]
        second[field] = []
    record["reviews"].append(second)
    record["final"]["resolutions"].append({"code": "unrelated", "field_path": f"{field}:{item}",
                                            "decision": "noop", "explanation": "unrelated format resolution",
                                            "arbitrator_id": "format-adjudicator",
                                            "arbitrated_at": ADJUDICATED_AT})
    records.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    _, checked = audit(database, manifest, clean, records)
    assert any(issue["code"] == "critical_disagreement_unresolved" for issue in checked[0]["issues"])


def test_freeze_rejects_review_file_changed_after_audit_before_writing(tmp_path, monkeypatch):
    database, manifest, clean, records, _ = fixture(tmp_path)
    original_audit = gold_module.audit

    def changed_after_audit(*args):
        report, checked = original_audit(*args)
        # Synthetic gate bypass only to exercise the audit-to-write race branch.
        report["ready_to_freeze"] = True
        records.write_text(records.read_text() + "{}\n")
        return report, checked

    monkeypatch.setattr(gold_module, "audit", changed_after_audit)
    output = tmp_path / "gold"
    with pytest.raises(ValueError, match="changed after audit"):
        freeze(database, manifest, clean, records, output, "format-race")
    assert not output.exists()


@pytest.mark.parametrize("field", ["reviewer_id", "arbitrator_id", "adjudicator_id"])
def test_blank_review_identity_rejected(tmp_path, field):
    *_, record = fixture(tmp_path)
    entry = {"reviewer_id": record["reviews"][0], "arbitrator_id": record["final"]["resolutions"][0],
             "adjudicator_id": record["final"]}[field]
    entry[field] = " \t　"
    with pytest.raises(ValueError, match=field):
        ReviewRecord.model_validate(record)


@pytest.mark.parametrize("padding", ["", " \t　"])
def test_duplicate_identity_does_not_count_twice(tmp_path, padding):
    db, manifest, clean, records, record = fixture(tmp_path)
    second = copy.deepcopy(record["reviews"][0])
    second["reviewer_id"] = padding + second["reviewer_id"] + padding
    record["reviews"].append(second)
    records.write_text(json.dumps(record))
    report, checked = audit(db, manifest, clean, records)
    assert "duplicate_reviewer" in {issue["code"] for issue in checked[0]["issues"]}
    assert checked[0]["double_reviewed"] is True
    assert checked[0]["distinct_reviewer_count"] == 1
    assert report["double_reviewed"] == 0
    only_duplicate = dict(checked[0], issues=[{"code": "duplicate_reviewer"}])
    assert _coverage_summary([only_duplicate])[2] == 0


@pytest.mark.parametrize(("time", "invalid"), [
    ("2026-11-18T17:00:00+08:00", False),
    ("2026-11-18T17:00:01+08:00", True),
])
def test_arbitration_must_not_follow_final_decision(tmp_path, time, invalid):
    db, manifest, clean, records, record = fixture(tmp_path)
    record["final"]["resolutions"][0]["arbitrated_at"] = time
    records.write_text(json.dumps(record))
    _, checked = audit(db, manifest, clean, records)
    codes = {issue["code"] for issue in checked[0]["issues"]}
    assert ("arbitration_after_adjudication" in codes) is invalid
