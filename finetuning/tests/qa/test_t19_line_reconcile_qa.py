"""Independent T19 line-candidate tamper matrix using offline fixture transport."""

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import CallBudget
from recipe_distillation.contract import TaskMode
from recipe_distillation.cost_ledger import reconcile
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.teacher import TeacherClient, TeacherConfig, TeacherPipeline


def _line_candidate_fixture(tmp_path, prompt_version="t08-1.5-line-coupled"):
    pair = json.loads((Path(__file__).resolve().parents[2] / "examples/t07_pair.json").read_text())

    def line_form(node):
        if isinstance(node, list):
            return [line_form(item) for item in node]
        if isinstance(node, dict):
            if set(node) == {"start", "end", "quote"}:
                return {"line": 1, "quote": node["quote"]}
            return {key: line_form(value) for key, value in node.items()}
        return node

    wire = line_form(pair["direct"])
    for claim in wire["claims"]:
        claim["estimate_reason"] = None
    answer = json.dumps(wire, ensure_ascii=False)
    digest = "7f7bbba6c2f821efa809745bb04bfe53de9110622717f4da487731fb9796f646"
    database = tmp_path / "line.sqlite"
    store = DataStore(database)
    source = SourceInput(source_id="qa-self-authored", family_id="qa-self-authored",
                         url="https://example.org/qa", fetched_at=datetime.now(timezone.utc),
                         license_basis="self-authored test fixture", raw_text=pair["source_text"])
    version, _ = store.import_source(source)
    task = store.create_task(source.source_id, version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
    assert store.claim_stage(task, "clean")
    store.complete_stage(task, "clean", {"text": pair["source_text"]})

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qa-model:latest",
                                                           "digest": digest}]})
        return httpx.Response(200, json={"model": "qa-model:latest", "done_reason": "stop",
                                         "message": {"content": answer},
                                         "prompt_eval_count": 100, "eval_count": 50})

    client = TeacherClient(TeacherConfig(
        provider="ollama", model="qa-model:latest", revision=digest, model_digest=digest,
        route="direct", prompt_version=prompt_version,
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
            store.connection.execute(
                "UPDATE stages SET payload_json=? WHERE task_id=? AND layer='labeled'",
                (json.dumps(stage, ensure_ascii=False), result["task_id"]))
    finally:
        client.close()
        store.close()
    card = tmp_path / "rates.json"
    card.write_text(json.dumps({"version": "t19-rate-card-1", "currency": "USD",
        "effective_date": "2026-11-17", "teacher_provider": "deepseek",
        "teacher_model": "deepseek-chat", "rates": {
            "search": {"unit": "call", "usd": "0.00075"},
            "fetch": {"unit": "call", "usd": "0.00075"},
            "teacher_input": {"unit": "million_tokens", "usd": "0.30"},
            "teacher_output": {"unit": "million_tokens", "usd": "1.20"}}}))
    return database, card, answer, result["task_id"]


def _tamper(database, target):
    with sqlite3.connect(database) as db:
        if target == "source_text":
            db.execute("UPDATE sources SET raw_text=raw_text || '伪造追加'")
        elif target in {"canonical_quote", "protocol", "candidate_prompt"}:
            stage = json.loads(db.execute(
                "SELECT payload_json FROM stages WHERE layer='labeled'").fetchone()[0])
            label = stage["label"]
            if target == "canonical_quote":
                label["output"]["claims"][0]["evidence"][0]["quote"] = "伪造"
            elif target == "protocol":
                label.pop("evidence_protocol")
            else:
                label["prompt_version"] = "t08-1.2-line"
            db.execute("UPDATE stages SET payload_json=? WHERE layer='labeled'",
                       (json.dumps(stage, ensure_ascii=False),))
        elif target == "stale_answer_hash":
            db.execute("UPDATE teacher_attempts SET answer_content=answer_content || ' '")
        elif target == "rewritten_answer_hash":
            answer = json.dumps({"t07_success": {"claims": []}}, ensure_ascii=False)
            db.execute("UPDATE teacher_attempts SET answer_content=?,answer_sha256=?",
                       (answer, hashlib.sha256(answer.encode()).hexdigest()))
        elif target == "missing_wire_evidence":
            answer = json.loads(db.execute(
                "SELECT answer_content FROM teacher_attempts").fetchone()[0])
            answer["claims"][0].pop("evidence")
            changed = json.dumps(answer, ensure_ascii=False)
            db.execute("UPDATE teacher_attempts SET answer_content=?,answer_sha256=?",
                       (changed, hashlib.sha256(changed.encode()).hexdigest()))
        elif target == "missing_wire_reason":
            answer = json.loads(db.execute(
                "SELECT answer_content FROM teacher_attempts").fetchone()[0])
            answer["claims"][0].pop("estimate_reason")
            changed = json.dumps(answer, ensure_ascii=False)
            db.execute("UPDATE teacher_attempts SET answer_content=?,answer_sha256=?",
                       (changed, hashlib.sha256(changed.encode()).hexdigest()))
        elif target == "attempt_prompt_hash":
            db.execute("UPDATE teacher_attempts SET prompt_hash=?", ("0" * 64,))
        elif target == "attempt_usage":
            db.execute("UPDATE teacher_attempts SET usage_json=?",
                       ('{"prompt_tokens":101,"completion_tokens":50}',))


@pytest.mark.parametrize("target", [
    "source_text", "canonical_quote", "protocol", "candidate_prompt",
    "stale_answer_hash", "rewritten_answer_hash", "missing_wire_evidence",
    "missing_wire_reason",
    "attempt_prompt_hash", "attempt_usage",
])
@pytest.mark.parametrize("prompt_version", [
    "t08-1.5-line-coupled", "t08-1.6-line-duration-guide",
])
def test_line_candidate_tamper_fails_closed_without_erasing_attempt_cost(
        tmp_path, target, prompt_version):
    database, card, _, _ = _line_candidate_fixture(tmp_path, prompt_version)
    baseline = reconcile(database, card)
    assert baseline["summary"]["live_candidates"] == 1
    assert baseline["lines"][0]["status"] == "candidate"
    assert baseline["summary"]["unknown_local_resource_attempts"] == 1

    _tamper(database, target)
    report = reconcile(database, card)
    assert report["summary"]["live_candidates"] == 0
    assert report["lines"][0]["status"] == "answer_unconverted"
    assert report["summary"]["all_attempts"] == baseline["summary"]["all_attempts"]
    assert report["summary"]["live_attempts"] == baseline["summary"]["live_attempts"]
    assert report["summary"]["unknown_local_resource_attempts"] == 1
    assert report["cost_categories"]["local_teacher"]["cash_usd"] is None
    assert report["summary"]["all_in_unit_cost_usd"] is None
    assert report["summary"]["api_tariff_per_candidate_estimate_usd"] is None
