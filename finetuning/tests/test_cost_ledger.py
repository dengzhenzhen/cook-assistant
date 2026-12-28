"""Self-authored offline T19 ledger fixtures; no paid call or human review."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import CallBudget, RequestFailure
from recipe_distillation.contract import TaskMode
from recipe_distillation.cost_ledger import (
    PersistentBudget,
    project_scenarios,
    reconcile,
    reconcile_training,
)
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.teacher import TeacherClient, TeacherConfig, TeacherPipeline


def _fixture(tmp_path):
    database = tmp_path / "fixture.sqlite"
    db = sqlite3.connect(database)
    db.executescript("""
        CREATE TABLE sources (source_id TEXT, version INTEGER, content_hash TEXT);
        CREATE TABLE stages (task_id TEXT, layer TEXT, status TEXT, payload_json TEXT);
        CREATE TABLE collection_attempts (
            id INTEGER PRIMARY KEY, seed_id TEXT, mode TEXT, kind TEXT, target_url TEXT,
            status_code INTEGER, billable INTEGER, estimated_cost_usd REAL,
            actual_cost_usd REAL);
        CREATE TABLE teacher_attempts (
            id INTEGER PRIMARY KEY, task_id TEXT, source_id TEXT, source_version INTEGER,
            raw_hash TEXT, clean_hash TEXT, request_kind TEXT, transport_mode TEXT,
            provider TEXT, model TEXT, usage_json TEXT, answer_sha256 TEXT,
            answer_content TEXT, error_code TEXT,
            estimated_cost_usd REAL);
    """)
    db.executemany("INSERT INTO sources VALUES (?,?,?)", [
        ("source", 1, "raw"), ("toy-source", 1, "raw")])
    db.executemany("INSERT INTO collection_attempts VALUES (?,?,?,?,?,?,?,?,?)", [
        (1, "seed", "LIVE", "search", None, 200, 1, .00075, None),
        (2, "seed", "LIVE", "fetch", "https://example.test", 500, 1, .00075, None),
        (3, "seed", "LIVE", "fetch", "https://example.test", 200, 1, .00075, None),
        (4, "seed", "SIMULATED", "search", None, 200, 0, 0, None),
    ])
    answer = json.dumps({"ok": True})
    answer_hash = hashlib.sha256(answer.encode()).hexdigest()
    db.executemany("INSERT INTO teacher_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
        (1, "task", "source", 1, "raw", "clean", "initial", "LIVE", "deepseek",
         "deepseek-chat", None, None, None, "invalid_response_shape", .01),
        (2, "task", "source", 1, "raw", "clean", "repair", "LIVE", "deepseek",
         "deepseek-chat", '{"prompt_tokens":100,"completion_tokens":20}',
         answer_hash, answer, None, .000054),
        (3, "toy", "toy-source", 1, "raw", "clean", "initial", "SIMULATED", "local",
         "local", None, "toy-answer", "{}", None, 0),
    ])
    label = {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
             "provider_mode": "LIVE", "attempt_ids": [1, 2], "source_id": "source",
             "source_version": 1, "raw_hash": "raw", "clean_hash": "clean",
             "model": "deepseek-chat", "output": {"ok": True}}
    db.execute("INSERT INTO stages VALUES (?,?,?,?)", (
        "task", "labeled", "succeeded", json.dumps({"label": label})))
    db.commit()
    db.close()
    card = tmp_path / "rate.json"
    card.write_text(json.dumps({"version": "t19-rate-card-1", "currency": "USD",
                                "effective_date": "2026-11-17", "teacher_provider": "deepseek",
                                "teacher_model": "deepseek-chat", "rates": {
                                    "search": {"unit": "call", "usd": "0.00075"},
                                    "fetch": {"unit": "call", "usd": "0.00075"},
                                    "teacher_input": {"unit": "million_tokens", "usd": "0.30"},
                                    "teacher_output": {"unit": "million_tokens", "usd": "1.20"}}}))
    return database, card


def test_reconcile_preserves_retries_missing_usage_and_unknown_invoice(tmp_path):
    database, card = _fixture(tmp_path)
    report = reconcile(database, card)
    assert report["summary"]["all_attempts"] == 7
    assert report["summary"]["live_attempts"] == 5
    assert report["summary"]["live_candidates"] == 1
    assert report["summary"]["unknown_actual_attempts"] == 5
    assert report["summary"]["api_invoice_per_candidate_usd"] is None
    assert report["summary"]["tariff_estimate_usd"] == "0.002304"
    assert report["cost_categories"]["local_teacher"]["rental_usd"] is None
    assert report["cost_categories"]["human"]["reviewer_minutes"] is None
    assert report["scale_scenarios"]["10000"].startswith("BLOCKED")
    assert report["lines"][4]["usage"] is None
    invoice = tmp_path / "invoice.json"
    invoice.write_text(json.dumps([{"table": "teacher_attempts", "attempt_id": 2,
                                   "invoice_id": "invoice-line-2", "currency": "USD",
                                   "actual_usd": "0.000054"}]))
    second = reconcile(database, card, invoice)
    assert second["summary"]["invoice_verified_usd"] == "0.000054"
    assert second["summary"]["unknown_actual_attempts"] == 4
    assert second["input_sha256"]["sqlite_rows"] == report["input_sha256"]["sqlite_rows"]
    with sqlite3.connect(database) as db:
        db.execute("UPDATE teacher_attempts SET raw_hash='changed' WHERE id=2")
    with pytest.raises(ValueError, match="raw hash differs"):
        reconcile(database, card)


def test_invoice_must_bind_existing_attempt_and_card_model(tmp_path):
    database, card = _fixture(tmp_path)
    invoice = tmp_path / "invoice.json"
    invoice.write_text(json.dumps([{"table": "teacher_attempts", "attempt_id": 999,
                                   "invoice_id": "unmatched", "currency": "USD", "actual_usd": "1"}]))
    with pytest.raises(ValueError, match="missing attempt"):
        reconcile(database, card, invoice)
    data = json.loads(card.read_text())
    data["teacher_model"] = "different"
    card.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="provider/model"):
        reconcile(database, card)


def test_rejected_answer_hash_does_not_become_candidate(tmp_path):
    database, card = _fixture(tmp_path)
    with sqlite3.connect(database) as db:
        db.execute("UPDATE teacher_attempts SET error_code='thinking_content' WHERE id=2")
    result = reconcile(database, card)
    assert result["lines"][5]["status"] == "failed"
    assert result["summary"]["live_candidates"] == 0
    assert result["summary"]["api_invoice_per_candidate_usd"] is None


@pytest.mark.parametrize("provider", ["local", "ollama"])
def test_live_local_teacher_cost_stays_unknown_without_resource_measurement(tmp_path, provider):
    database, card = _fixture(tmp_path)
    with sqlite3.connect(database) as db:
        db.execute("UPDATE teacher_attempts SET transport_mode='LIVE', provider=? WHERE id=3", (provider,))
    result = reconcile(database, card)
    assert result["status"] == "PARTIAL_UNKNOWN"
    assert result["summary"]["unknown_local_resource_attempts"] == 1
    assert result["cost_categories"]["local_teacher"]["cash_usd"] is None


def _line_candidate_fixture(tmp_path, prompt_version="t08-1.4-line-evidence"):
    pair = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())

    def as_line(node):
        if isinstance(node, list):
            return [as_line(item) for item in node]
        if isinstance(node, dict):
            if set(node) == {"start", "end", "quote"}:
                return {"line": 1, "quote": node["quote"]}
            return {key: as_line(item) for key, item in node.items()}
        return node

    wire = as_line(pair["direct"])
    if prompt_version in {"t08-1.5-line-coupled", "t08-1.6-line-duration-guide"}:
        for claim in wire["claims"]:
            claim["estimate_reason"] = None
    answer = json.dumps(wire, ensure_ascii=False)
    digest = "7f7bbba6c2f821efa809745bb04bfe53de9110622717f4da487731fb9796f646"
    database = tmp_path / "line-teacher.sqlite"
    store = DataStore(database)
    source = SourceInput(source_id="self-authored", family_id="self-authored",
                         url="https://example.org/fixture", fetched_at=datetime.now(timezone.utc),
                         license_basis="self-authored test fixture", raw_text=pair["source_text"])
    version, _ = store.import_source(source)
    task = store.create_task(source.source_id, version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
    assert store.claim_stage(task, "clean")
    store.complete_stage(task, "clean", {"text": pair["source_text"]})

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.8-27b-q3:latest",
                                                           "digest": digest}]})
        return httpx.Response(200, json={"model": "qwen3.8-27b-q3:latest", "done_reason": "stop",
                                         "message": {"content": answer},
                                         "prompt_eval_count": 100, "eval_count": 50})

    client = TeacherClient(TeacherConfig(
        provider="ollama", model="qwen3.8-27b-q3:latest", revision=digest,
        model_digest=digest, route="direct", prompt_version=prompt_version,
        evidence_protocol="line_quote_v1", local_base_url="http://127.0.0.1:11434"),
        httpx.MockTransport(handler))
    try:
        result = TeacherPipeline(store, client, CallBudget(
            1, 0, simulated=True, price_per_call_usd=0)).run(source.source_id)
        assert result["status"] == "candidate"
        stage = store.stage(result["task_id"], "labeled")["payload"]
        stage["label"]["provider_mode"] = "LIVE"
        with store.connection:
            store.connection.execute("UPDATE teacher_attempts SET transport_mode='LIVE'")
            store.connection.execute("UPDATE stages SET payload_json=? WHERE task_id=? AND layer='labeled'",
                                     (json.dumps(stage, ensure_ascii=False), result["task_id"]))
    finally:
        client.close()
        store.close()
    _, card = _fixture(tmp_path)
    return database, card, answer, result["task_id"]


@pytest.mark.parametrize("prompt_version", ["t08-1.3-line-schema", "t08-1.4-line-evidence",
                                           "t08-1.5-line-coupled", "t08-1.6-line-duration-guide"])
def test_line_answer_replay_attests_local_candidate_without_zeroing_hardware(tmp_path, prompt_version):
    database, card, _, task_id = _line_candidate_fixture(tmp_path, prompt_version)
    report = reconcile(database, card)
    assert report["summary"]["live_candidates"] == 1
    assert report["summary"]["unknown_local_resource_attempts"] == 1
    assert report["cost_categories"]["local_teacher"]["cash_usd"] is None
    assert report["summary"]["all_in_unit_cost_usd"] is None
    assert report["lines"][0]["status"] == "candidate"
    with sqlite3.connect(database) as db:
        stage = json.loads(db.execute("SELECT payload_json FROM stages WHERE task_id=? AND layer='labeled'",
                                      (task_id,)).fetchone()[0])
        stage["label"]["output"]["claims"][0]["evidence"][0]["quote"] = "forged"
        db.execute("UPDATE stages SET payload_json=? WHERE task_id=? AND layer='labeled'",
                   (json.dumps(stage, ensure_ascii=False), task_id))
    assert reconcile(database, card)["summary"]["live_candidates"] == 0


@pytest.mark.parametrize("change", ["wrapped", "missing_evidence"])
def test_line_answer_sha_and_prompt_binding_reject_changed_wire(tmp_path, change):
    database, card, answer, _ = _line_candidate_fixture(tmp_path)
    with sqlite3.connect(database) as db:
        wire = json.loads(answer)
        if change == "wrapped":
            wire = {"t07_success": wire}
        else:
            wire["claims"][0].pop("evidence")
        changed = json.dumps(wire, ensure_ascii=False)
        db.execute("UPDATE teacher_attempts SET answer_content=?,answer_sha256=?",
                   (changed, hashlib.sha256(changed.encode()).hexdigest()))
    assert reconcile(database, card)["summary"]["live_candidates"] == 0
    with sqlite3.connect(database) as db:
        db.execute("UPDATE teacher_attempts SET answer_content=?,answer_sha256=?,prompt_hash=?",
                   (answer, hashlib.sha256(answer.encode()).hexdigest(), "0" * 64))
    assert reconcile(database, card)["summary"]["live_candidates"] == 0


def test_replay_rejects_stale_snapshot_and_source_mismatch(tmp_path):
    database, card = _fixture(tmp_path)
    report = tmp_path / "report.json"
    report.write_text(json.dumps(reconcile(database, card)))
    script = Path(__file__).resolve().parents[1] / "scripts/cost_ledger.py"
    command = [sys.executable, str(script), "replay", "--database", str(database),
               "--rate-card", str(card), "--report", str(report)]
    env = {**os.environ, "PYTHONPATH": "backend:finetuning/src"}
    assert subprocess.run(command, env=env, capture_output=True).returncode == 0
    with sqlite3.connect(database) as db:
        db.execute("UPDATE collection_attempts SET billable=0 WHERE id=2")
    changed = subprocess.run(command, env=env, capture_output=True, text=True)
    assert changed.returncode != 0 and "snapshot changed" in changed.stderr


def test_persistent_budget_exact_boundary_resume_and_corruption(tmp_path):
    path = tmp_path / "budget-state.json"
    budget = PersistentBudget(path, max_calls=2, max_usd="0.000000000001",
                              max_training_seconds="3", price_usd="0.0000000000005")
    budget.reserve("call-1", training_seconds="1")
    budget.reserve("call-1", training_seconds="1")
    assert len(json.loads(path.read_text())["reservations"]) == 1
    budget.reserve("call-2", training_seconds="2")
    with pytest.raises(ValueError, match="exhausted"):
        budget.reserve("call-3")
    with pytest.raises(ValueError, match="changed"):
        budget.reserve("call-2", training_seconds="1")
    with pytest.raises(ValueError, match="understate"):
        budget.reserve("cheap", usd="0")
    budget.max_usd = float("nan")
    with pytest.raises(ValueError, match="finite"):
        budget.reserve("call-3")
    budget.max_usd = "0.000000000001"
    state = json.loads(path.read_text())
    state["reservations"]["call-1"]["usd"] = "NaN"
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="finite"):
        budget.reserve("call-3")


def test_existing_id_still_checks_saved_aggregate_cap(tmp_path):
    path = tmp_path / "budget.json"
    budget = PersistentBudget(path, max_calls=2, max_usd="2",
                              max_training_seconds="2", price_usd="1")
    budget.reserve("first", training_seconds="1")
    state = json.loads(path.read_text())
    state["reservations"]["tampered"] = {"calls": 2, "usd": "2",
                                             "training_seconds": "2", "kind": "generic"}
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="exceeds"):
        budget.reserve("first", training_seconds="1")


def test_live_call_budget_reserves_hot_state_before_attempt_and_reconciles(tmp_path):
    database, card = _fixture(tmp_path)
    state = tmp_path / "hot.json"
    persistent = PersistentBudget(state, max_calls=1, max_usd="0.00075",
                                  max_training_seconds="1", price_usd="0.00075")
    first = CallBudget(2, 1, True, price_per_call_usd=.00075,
                       persistent_budget=persistent)
    reservation_id = first.reserve(kind="search")
    assert reservation_id in json.loads(state.read_text())["reservations"]
    second = CallBudget(2, 1, True, price_per_call_usd=.00075,
                        persistent_budget=persistent)
    with pytest.raises(RequestFailure, match="budget_exhausted"):
        second.reserve()
    with sqlite3.connect(database) as db:
        db.execute("ALTER TABLE collection_attempts ADD COLUMN reservation_id TEXT")
        db.execute("UPDATE collection_attempts SET reservation_id=? WHERE id=1", (reservation_id,))
    result = reconcile(database, card, budget_state=state)
    assert result["reservation_reconciliation"]["matched_attempts"] == 1
    assert result["reservation_reconciliation"]["reserved_without_attempt"] == []
    assert result["reservation_reconciliation"]["historical_unbound_attempts"] == 4


def test_frozen_price_floor_above_and_below_provider_floor(tmp_path):
    high = PersistentBudget(tmp_path / "high.json", max_calls=1, max_usd="0.001",
                            max_training_seconds="1", price_usd="0.001")
    budget = CallBudget(1, 0.001, True, price_per_call_usd=.00075,
                        persistent_budget=high)
    key = budget.reserve(kind="search")
    assert json.loads(high.path.read_text())["reservations"][key]["usd"] == "0.001"
    low = PersistentBudget(tmp_path / "low.json", max_calls=1, max_usd="0.00075",
                           max_training_seconds="1", price_usd="0.0005")
    budget = CallBudget(1, .00075, True, price_per_call_usd=.00075,
                        persistent_budget=low)
    key = budget.reserve(kind="fetch")
    assert json.loads(low.path.read_text())["reservations"][key]["usd"] == "0.00075"


@pytest.mark.parametrize("change", ["zero_calls", "wrong_kind"])
def test_reconciliation_rejects_invalid_bound_reservation(tmp_path, change):
    database, card = _fixture(tmp_path)
    state = tmp_path / "hot.json"
    budget = PersistentBudget(state, max_calls=1, max_usd="0.00075",
                              max_training_seconds="1", price_usd="0.00075")
    budget.reserve("bound", kind="search")
    with sqlite3.connect(database) as db:
        db.execute("ALTER TABLE collection_attempts ADD COLUMN reservation_id TEXT")
        db.execute("UPDATE collection_attempts SET reservation_id='bound' WHERE id=1")
    saved = json.loads(state.read_text())
    if change == "zero_calls":
        saved["reservations"]["bound"]["calls"] = 0
    else:
        saved["reservations"]["bound"]["kind"] = "fetch"
    state.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="call count or kind"):
        reconcile(database, card, budget_state=state)


def test_scenarios_use_reviewed_yield_and_variable_assumptions(tmp_path):
    database, card = _fixture(tmp_path)
    report = reconcile(database, card)
    pilot = {"version": "t19-reviewed-pilot-1", "records": [
        {"source_id": "source", "source_version": 1, "effective": True,
         "reviewer": "declared-human", "reviewed_at": "2026-11-30"}]}
    scenario = {"yield_factor": "0.8", "attempts_per_candidate": "2",
                "input_tokens": "100", "output_tokens": "20", "review_minutes": "5",
                "local_tokens_per_second": "10", "hardware_usd_per_hour": "1",
                "human_usd_per_hour": "10", "usd_to_local_currency": "7",
                "search_usd_per_call": "0.00075", "fetch_usd_per_call": "0.00075",
                "teacher_input_usd_per_million": "0.30",
                "teacher_output_usd_per_million": "1.20"}
    assumptions = {"version": "t19-scenario-assumptions-1",
                   "scenarios": {name: dict(scenario) for name in ("low", "mid", "high")}}
    projected = project_scenarios(report, pilot, assumptions)
    assert projected["scenarios"]["mid"]["targets"]["10000"]["required_candidates"] == 12500
    assumptions["scenarios"]["high"]["attempts_per_candidate"] = "3"
    changed = project_scenarios(report, pilot, assumptions)
    assert (changed["scenarios"]["high"]["targets"]["10000"]["api_estimate_usd"] !=
            projected["scenarios"]["high"]["targets"]["10000"]["api_estimate_usd"])
    pilot["records"][0]["effective"] = False
    with pytest.raises(ValueError, match="no effective"):
        project_scenarios(report, pilot, assumptions)


def test_training_resources_keep_configured_rate_separate_from_invoice(tmp_path):
    preflight = {"hourly_rate_usd": 2.0}
    digest = hashlib.sha256(json.dumps(preflight, sort_keys=True).encode()).hexdigest()
    final = {"real_model_training": True, "execution_scope": "FULL_PILOT",
             "preflight": preflight, "preflight_sha256": digest,
             "elapsed_seconds": 1800, "spent_usd": 1,
             "peak_gpu_memory_bytes": 1000, "train_rows": 2000}
    state = {"format": "t15-budget-state-1", "preflight_sha256": digest,
             "elapsed_seconds": 1800, "spent_usd": 1}
    final_file, state_file = tmp_path / "final.json", tmp_path / "state.json"
    final_file.write_text(json.dumps(final))
    state_file.write_text(json.dumps(state))
    result = reconcile_training(final_file, state_file)
    assert result["estimated_rental_usd"] == "1"
    assert result["invoice_declared_usd"] is None
    assert result["energy_kwh"] is None
    assert reconcile_training(final_file, state_file, "1.5")["invoice_declared_usd"] == "1.5"
    final["real_model_training"] = False
    final_file.write_text(json.dumps(final))
    with pytest.raises(ValueError, match="ineligible"):
        reconcile_training(final_file, state_file)


@pytest.mark.parametrize("fragment", [
    '"recipe":{}', '"extra":{"x":1,"x":2}', '"extra":NaN', '"extra":1e9999',
    '"extra":' + "[" * 2000 + "0" + "]" * 2000,
], ids=["duplicate", "nested", "nan", "overflow", "deep"])
def test_strict_live_answer_replay_keeps_unconverted_ledger_line(tmp_path, fragment):
    from recipe_distillation.cost_ledger import _answer_matches
    from recipe_distillation.gold_review import SourceRef, _live_attempt_matches

    database, card, answer, task = _line_candidate_fixture(tmp_path)
    wire = "{" + fragment + "," + answer[1:]
    with sqlite3.connect(database) as db:
        db.row_factory = sqlite3.Row
        stage = json.loads(db.execute(
            "SELECT payload_json FROM stages WHERE task_id=? AND layer='labeled'", (task,)
        ).fetchone()[0])
        label = stage["label"]
        ref = SourceRef(source_id=label["source_id"], source_version=label["source_version"],
                        family_id="self-authored", mode="retrieve_by_name",
                        raw_hash=label["raw_hash"], clean_hash=label["clean_hash"])
        assert _live_attempt_matches(db, task, ref, label)
        db.execute("UPDATE teacher_attempts SET answer_content=?,answer_sha256=?",
                   (wire, hashlib.sha256(wire.encode()).hexdigest()))
        assert not _live_attempt_matches(db, task, ref, label)
        attempt = dict(db.execute("SELECT * FROM teacher_attempts").fetchone())
        source = db.execute("SELECT raw_text FROM sources").fetchone()[0]
        assert not _answer_matches(attempt, label, source)
    report = reconcile(database, card)
    assert report["summary"]["live_candidates"] == 0
    assert report["lines"][0]["status"] == "answer_unconverted"
    assert report["lines"][0]["usage"] == {"prompt_tokens": 100, "completion_tokens": 50}
