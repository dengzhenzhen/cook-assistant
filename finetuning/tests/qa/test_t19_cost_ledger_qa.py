"""Independent self-authored T19 ledger checks; no paid calls or human labels."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import (
    Attempt,
    CallBudget,
    CollectionLedger,
    DeepSeekClient,
    DomainGate,
    RequestFailure,
)
from recipe_distillation.cost_ledger import PersistentBudget, reconcile
from recipe_distillation.data_store import DataStore
from recipe_distillation.teacher import TeacherClient, TeacherConfig


def _rate_card(path):
    path.write_text(json.dumps({"version": "t19-rate-card-1", "currency": "USD",
        "effective_date": "2026-11-17", "teacher_provider": "deepseek",
        "teacher_model": "deepseek-chat", "rates": {
            "search": {"unit": "call", "usd": "0.00075"},
            "fetch": {"unit": "call", "usd": "0.00075"},
            "teacher_input": {"unit": "million_tokens", "usd": "0.30"},
            "teacher_output": {"unit": "million_tokens", "usd": "1.20"}}}))


def test_failed_teacher_answer_hash_does_not_create_candidate(tmp_path):
    database, card = tmp_path / "attempts.sqlite", tmp_path / "rates.json"
    _rate_card(card)
    with sqlite3.connect(database) as db:
        db.execute("""CREATE TABLE teacher_attempts (
            id INTEGER PRIMARY KEY, task_id TEXT, source_id TEXT, source_version INTEGER,
            raw_hash TEXT, clean_hash TEXT, request_kind TEXT, transport_mode TEXT,
            provider TEXT, model TEXT, usage_json TEXT, answer_sha256 TEXT,
            error_code TEXT, estimated_cost_usd REAL)""")
        db.execute("INSERT INTO teacher_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (1, "task-1", "source-1", 1, "raw", "clean", "initial", "LIVE",
                    "deepseek", "deepseek-chat", '{"prompt_tokens":10,"completion_tokens":5}',
                    "hash-of-rejected-answer", "thinking_content", 0.000009))
    report = reconcile(database, card)
    assert report["summary"]["live_attempts"] == 1
    assert report["lines"][0]["status"] == "failed"
    assert report["summary"]["live_candidates"] == 0
    assert report["summary"]["api_invoice_per_candidate_usd"] is None


def test_successful_teacher_candidate_requires_matching_stage_and_answer(tmp_path):
    database, card = tmp_path / "attempts.sqlite", tmp_path / "rates.json"
    _rate_card(card)
    answer = json.dumps({"status": "success"})
    digest = hashlib.sha256(answer.encode()).hexdigest()
    label = {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
             "provider_mode": "LIVE", "attempt_ids": [1], "source_id": "source-1",
             "source_version": 1, "raw_hash": "raw", "clean_hash": "clean",
             "model": "deepseek-chat", "output": {"status": "success"}}
    with sqlite3.connect(database) as db:
        db.executescript("""CREATE TABLE sources (
            source_id TEXT, version INTEGER, content_hash TEXT);
            CREATE TABLE stages (task_id TEXT, layer TEXT, status TEXT, payload_json TEXT);
            CREATE TABLE teacher_attempts (
            id INTEGER PRIMARY KEY, task_id TEXT, source_id TEXT, source_version INTEGER,
            raw_hash TEXT, clean_hash TEXT, request_kind TEXT, transport_mode TEXT,
            provider TEXT, model TEXT, usage_json TEXT, answer_sha256 TEXT,
            answer_content TEXT, error_code TEXT, estimated_cost_usd REAL);""")
        db.execute("INSERT INTO sources VALUES (?,?,?)", ("source-1", 1, "raw"))
        db.execute("INSERT INTO stages VALUES (?,?,?,?)", (
            "task-1", "labeled", "succeeded", json.dumps({"label": label})))
        db.execute("INSERT INTO teacher_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            1, "task-1", "source-1", 1, "raw", "clean", "initial", "LIVE",
            "deepseek", "deepseek-chat", '{"prompt_tokens":10,"completion_tokens":5}',
            digest, answer, None, 0.000009))
    report = reconcile(database, card)
    assert report["summary"]["live_candidates"] == 1
    assert report["lines"][0]["status"] == "candidate"
    with sqlite3.connect(database) as db:
        label["clean_hash"] = "wrong-clean"
        db.execute("UPDATE stages SET payload_json=?", (json.dumps({"label": label}),))
    assert reconcile(database, card)["summary"]["live_candidates"] == 0
    with sqlite3.connect(database) as db:
        label["clean_hash"] = "clean"
        label["output"] = {"status": "wrong"}
        db.execute("UPDATE stages SET payload_json=?", (json.dumps({"label": label}),))
    assert reconcile(database, card)["summary"]["live_candidates"] == 0


def test_existing_reservation_rejects_saved_total_above_hard_cap(tmp_path):
    path = tmp_path / "hot.json"
    budget = PersistentBudget(path, max_calls=2, max_usd="2", max_training_seconds="2",
                              price_usd="1")
    budget.reserve("first", training_seconds="1")
    state = json.loads(path.read_text())
    state["reservations"]["tampered"] = {"calls": 2, "usd": "2",
                                             "training_seconds": "2", "kind": "generic"}
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="exceeds|invalid|budget"):
        budget.reserve("first", training_seconds="1")


def test_concurrent_reservations_stop_at_exact_decimal_caps_and_resume(tmp_path):
    path = tmp_path / "hot.json"
    budget = PersistentBudget(path, max_calls=3, max_usd="0.0000000000015",
                              max_training_seconds="3", price_usd="0.0000000000005")

    def reserve(index):
        try:
            budget.reserve(f"attempt-{index}", training_seconds="1")
            return True
        except ValueError as error:
            assert "exhausted" in str(error)
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(reserve, range(10)))
    assert sum(results) == 3
    state = json.loads(path.read_text())
    assert len(state["reservations"]) == 3
    assert sum(int(row["calls"]) for row in state["reservations"].values()) == 3
    second = PersistentBudget(path, max_calls=3, max_usd="0.0000000000015",
                              max_training_seconds="3", price_usd="0.0000000000005")
    winner = next(key for key in state["reservations"])
    assert second.reserve(winner, training_seconds="1") == state
    with pytest.raises(ValueError, match="changed"):
        second.reserve(winner, training_seconds="0")


def test_live_t05_retry_reserves_before_each_offline_http_attempt_and_reconciles(tmp_path):
    calls = []

    class OfflineTransport(httpx.BaseTransport):
        def handle_request(self, request):
            calls.append(request.url.path)
            return httpx.Response(500) if len(calls) == 1 else httpx.Response(200, json={
                "results": [{"url": "https://example.org/self-authored"}]})

    state = tmp_path / "hot.json"
    persistent = PersistentBudget(state, max_calls=2, max_usd="0.00150",
                                  max_training_seconds="1", price_usd="0.00075")
    client = DeepSeekClient("TEST_ONLY_NO_LIVE_KEY", transport=OfflineTransport(),
                            max_attempts=2, backoff_seconds=0,
                            gate=DomainGate(interval_seconds=0))
    try:
        budget = CallBudget(2, 0.0015, True, price_per_call_usd=0.00075,
                            persistent_budget=persistent)
        _, attempts = client.request("search", {"query": "自编菜"}, budget,
                                     time.monotonic() + 5)
        assert calls == ["/v1/tools/search", "/v1/tools/search"]
        ids = [item.reservation_id for item in attempts]
        assert len(ids) == len(set(ids)) == 2 and all(ids)
        saved = json.loads(state.read_text())["reservations"]
        assert [saved[key]["kind"] for key in ids] == ["search", "search"]
        assert [saved[key]["calls"] for key in ids] == [1, 1]
        assert [item.status_code for item in attempts] == [500, 200]
        store = DataStore(tmp_path / "attempts.sqlite")
        try:
            CollectionLedger(store).attempts("self-authored-seed", "LIVE", None, attempts)
        finally:
            store.close()
        card = tmp_path / "rates.json"
        _rate_card(card)
        report = reconcile(tmp_path / "attempts.sqlite", card, budget_state=state)
        assert report["reservation_reconciliation"]["matched_attempts"] == 2
        assert report["reservation_reconciliation"]["reserved_calls"] == 2
        assert report["reservation_reconciliation"]["reserved_without_attempt"] == []
        assert report["summary"]["unknown_actual_attempts"] == 1
        restarted = CallBudget(2, 0.0015, True, price_per_call_usd=0.00075,
                               persistent_budget=PersistentBudget(
                                   state, max_calls=2, max_usd="0.00150",
                                   max_training_seconds="1", price_usd="0.00075"))
        with pytest.raises(RequestFailure, match="budget_exhausted"):
            client.request("search", {"query": "重启后"}, restarted, time.monotonic() + 5)
        assert len(calls) == 2
    finally:
        client.close()


def test_live_t05_uses_higher_frozen_reservation_price(tmp_path):
    state = tmp_path / "hot.json"
    persistent = PersistentBudget(state, max_calls=1, max_usd="0.001",
                                  max_training_seconds="1", price_usd="0.001")
    budget = CallBudget(1, 0.001, True, price_per_call_usd=0.00075,
                        persistent_budget=persistent)
    reservation = budget.reserve()
    assert reservation in json.loads(state.read_text())["reservations"]
    assert json.loads(state.read_text())["reservations"][reservation]["usd"] == "0.001"
    lower_process_cap = CallBudget(1, 0.00075, True, price_per_call_usd=0.00075,
                                   persistent_budget=PersistentBudget(
                                       tmp_path / "other-hot.json", max_calls=1, max_usd="0.001",
                                       max_training_seconds="1", price_usd="0.001"))
    with pytest.raises(RequestFailure, match="budget_exhausted"):
        lower_process_cap.reserve(kind="search")
    assert not (tmp_path / "other-hot.json").exists()


@pytest.mark.parametrize("frozen_price, expected_usd", [
    ("0.001", "0.001"), ("0.0005", "0.00075"),
])
def test_live_t05_http_uses_max_of_frozen_and_provider_call_floor(
        tmp_path, frozen_price, expected_usd):
    requests = []

    class OfflineTransport(httpx.BaseTransport):
        def handle_request(self, request):
            requests.append(request.url.path)
            return httpx.Response(200, json={"results": [{"url": "https://example.org/a"}]})

    state = tmp_path / "hot.json"
    budget = CallBudget(1, 0.001, True, price_per_call_usd=0.00075,
                        persistent_budget=PersistentBudget(
                            state, max_calls=1, max_usd="0.001",
                            max_training_seconds="1", price_usd=frozen_price))
    client = DeepSeekClient("TEST_ONLY_NO_LIVE_KEY", transport=OfflineTransport(),
                            max_attempts=1, gate=DomainGate(interval_seconds=0))
    try:
        _, attempts = client.request("search", {"query": "自编菜"}, budget,
                                     time.monotonic() + 5)
        assert requests == ["/v1/tools/search"]
        saved = json.loads(state.read_text())["reservations"][attempts[0].reservation_id]
        assert saved == {"calls": 1, "usd": expected_usd,
                         "training_seconds": "0", "kind": "search"}
        assert budget.reserved_usd == Decimal(expected_usd)
    finally:
        client.close()


def test_legacy_hot_ledger_rejects_live_http_before_transport(tmp_path):
    requests = []

    class OfflineTransport(httpx.BaseTransport):
        def handle_request(self, request):
            requests.append(request.url.path)
            return httpx.Response(200, json={"results": []})

    state = tmp_path / "hot.json"
    state.write_text(json.dumps({"version": "t19-cost-ledger-1", "plan": {
        "max_calls": 1, "max_usd": "0.00075", "max_training_seconds": "1",
        "price_usd": "0.00075"}, "reservations": {}}))
    budget = CallBudget(1, 0.00075, True, price_per_call_usd=0.00075,
                        persistent_budget=PersistentBudget(
                            state, max_calls=1, max_usd="0.00075",
                            max_training_seconds="1", price_usd="0.00075"))
    client = DeepSeekClient("TEST_ONLY_NO_LIVE_KEY", transport=OfflineTransport(),
                            max_attempts=1, gate=DomainGate(interval_seconds=0))
    try:
        with pytest.raises(ValueError, match="version changed"):
            client.request("search", {"query": "旧账本"}, budget, time.monotonic() + 5)
        assert requests == []
    finally:
        client.close()


def test_live_t08_retry_reserves_before_each_offline_http_attempt(tmp_path):
    requests = []

    class OfflineTransport(httpx.BaseTransport):
        def handle_request(self, request):
            requests.append(request.url.path)
            if len(requests) == 1:
                return httpx.Response(500)
            return httpx.Response(200, json={"model": "self-authored-local",
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3}})

    state = tmp_path / "hot.json"
    persistent = PersistentBudget(state, max_calls=2, max_usd="0.002",
                                  max_training_seconds="1", price_usd="0.001")
    budget = CallBudget(2, 0.002, True, price_per_call_usd=0.001,
                        persistent_budget=persistent)
    client = TeacherClient(TeacherConfig(provider="local", model="self-authored-local",
        revision="self-authored", route="direct", max_tokens=64, max_http_attempts=2),
        transport=OfflineTransport())
    try:
        attempts = []
        result = client.request("自编原文", "自编清洗正文", budget, None, attempts.append)
        assert result is not None and result["status_code"] == 200
        assert requests == ["/v1/chat/completions", "/v1/chat/completions"]
        ids = [item["reservation_id"] for item in attempts]
        assert len(ids) == len(set(ids)) == 2 and all(ids)
        saved = json.loads(state.read_text())["reservations"]
        assert len(saved) == 2
        assert [saved[key]["kind"] for key in ids] == ["initial", "initial"]
        assert [saved[key]["calls"] for key in ids] == [1, 1]
        restarted = CallBudget(2, 0.002, True, price_per_call_usd=0.001,
                               persistent_budget=PersistentBudget(
                                   state, max_calls=2, max_usd="0.002",
                                   max_training_seconds="1", price_usd="0.001"))
        with pytest.raises(RequestFailure, match="budget_exhausted"):
            client.request("再次调用", "再次正文", restarted, None, attempts.append)
        assert len(requests) == 2
    finally:
        client.close()


def test_live_t08_repair_http_records_repair_reservation_kind(tmp_path):
    requests = []

    class OfflineTransport(httpx.BaseTransport):
        def handle_request(self, request):
            requests.append(request.url.path)
            return httpx.Response(200, json={"model": "self-authored-local",
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3}})

    state = tmp_path / "hot.json"
    budget = CallBudget(1, 0.001, True, price_per_call_usd=0.001,
                        persistent_budget=PersistentBudget(
                            state, max_calls=1, max_usd="0.001",
                            max_training_seconds="1", price_usd="0.001"))
    client = TeacherClient(TeacherConfig(provider="local", model="self-authored-local",
        revision="self-authored", route="direct", max_tokens=64, max_http_attempts=1),
        transport=OfflineTransport())
    try:
        attempts = []
        result = client.request("自编原文", "自编清洗正文", budget, "自编修复原因", attempts.append)
        assert result is not None and requests == ["/v1/chat/completions"]
        assert attempts[0]["request_kind"] == "repair"
        saved = json.loads(state.read_text())["reservations"][attempts[0]["reservation_id"]]
        assert saved["kind"] == "repair" and saved["calls"] == 1
    finally:
        client.close()


def test_live_clis_require_t19_plan_before_opening_database(tmp_path):
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    root = Path(__file__).resolve().parents[2]
    database = tmp_path / "must-not-open.sqlite"
    env = {**os.environ, "COOK_DEEPSEEK_API_KEY": "TEST_ONLY_NO_LIVE_KEY",
           "PYTHONPATH": "backend:finetuning/src"}
    commands = [
        [sys.executable, str(scripts / "collect_sources.py"), "--database", str(database),
         "deepseek", "--seed-id", "self-authored", "--dish-name", "自编菜",
         "--license-basis", "self-authored", "--allow-paid", "--max-calls", "1",
         "--max-cost-usd", "1"],
        [sys.executable, str(scripts / "teacher_candidate.py"), "--database", str(database),
         "--config", str(root / "configs/t08-deepseek-flash.json"),
         "--source-id", "self-authored", "--allow-paid", "--max-calls", "1",
         "--max-cost-usd", "1"],
    ]
    for command in commands:
        result = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
        assert result.returncode == 2 and "T19 plan" in result.stderr
        assert not database.exists()


def test_reconciliation_rejects_zero_call_reservation_bound_to_http_attempt(tmp_path):
    state = tmp_path / "hot.json"
    budget = PersistentBudget(state, max_calls=1, max_usd="0.00075",
                              max_training_seconds="1", price_usd="0.00075")
    budget.reserve("bound-http-attempt")
    store = DataStore(tmp_path / "attempts.sqlite")
    try:
        CollectionLedger(store).attempts("self-authored", "LIVE", None, [Attempt(
            "search", 200, None, True, 1, 0, 0.00075, "bound-http-attempt")])
    finally:
        store.close()
    saved = json.loads(state.read_text())
    saved["reservations"]["bound-http-attempt"]["calls"] = 0
    state.write_text(json.dumps(saved))
    card = tmp_path / "rates.json"
    _rate_card(card)
    with pytest.raises(ValueError, match="call|reservation|attempt"):
        reconcile(tmp_path / "attempts.sqlite", card, budget_state=state)
