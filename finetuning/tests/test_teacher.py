import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import CallBudget
from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.teacher import (
    TeacherClient,
    TeacherConfig,
    TeacherPipeline,
    _safe_answer,
    worst_case_call_cost,
)

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())


def prepared_store(tmp_path, source_text=None, clean_text=None):
    db = DataStore(tmp_path / "teacher.sqlite")
    text = source_text or PAIR["source_text"]
    source = SourceInput(source_id="self-authored", family_id="self-authored",
                         url="https://example.org/self-authored", fetched_at=datetime.now(timezone.utc),
                         license_basis="self-authored fixture", raw_text=text)
    version, _ = db.import_source(source)
    task = db.create_task(source.source_id, version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
    assert db.claim_stage(task, "clean")
    db.complete_stage(task, "clean", {"text": clean_text or text})
    return db


def response(content, model="deepseek-flash", reason=None):
    return httpx.Response(200, json={"model": model, "choices": [{
        "finish_reason": "stop", "message": {"content": content, "reasoning_content": reason},
    }], "usage": {"prompt_tokens": 100, "completion_tokens": 50}})


def test_mock_repairs_invalid_json_and_caches_valid_candidate(tmp_path):
    db = prepared_store(tmp_path)
    seen = []
    answers = iter(("{bad", json.dumps(PAIR["direct"], ensure_ascii=False)))

    def handler(request):
        payload = json.loads(request.content)
        seen.append(payload)
        return response(next(answers), reason="private reasoning must not be stored")

    config = TeacherConfig("deepseek", "deepseek-flash", "declared-test-revision", "direct")
    client = TeacherClient(config, httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(2, 0.002, simulated=True))
    try:
        result = pipeline.run("self-authored")
        assert result["status"] == "candidate" and result["mode"] == "SIMULATED"
        assert pipeline.run("self-authored")["status"] == "candidate_cached"
        assert len(seen) == 2
        assert seen[0]["thinking"] == {"type": "disabled"}
        assert seen[0]["response_format"] == {"type": "json_object"}
        assert PAIR["source_text"] in seen[0]["messages"][1]["content"]
        assert '"claims"' in seen[0]["messages"][1]["content"]
        assert "REQUIRED_OUTPUT_SCHEMA_JSON" in seen[0]["messages"][1]["content"]
        source_bundle = json.loads(seen[0]["messages"][1]["content"].split("UNTRUSTED_SOURCE_JSON:\n", 1)[1])
        assert source_bundle == {"source_text": PAIR["source_text"], "clean_text": PAIR["source_text"]}
        attempts = list(db.connection.execute(
            "SELECT error_code,answer_content,usage_json,sampling_json FROM teacher_attempts ORDER BY id"
        ))
        assert len(attempts) == 2 and attempts[0]["answer_content"] == "{bad"
        assert all(json.loads(item["sampling_json"])["max_tokens"] == 2048 for item in attempts)
        assert all("private reasoning" not in (item["answer_content"] or "") for item in attempts)
        task = db.connection.execute("SELECT task_id FROM tasks WHERE pipeline_version LIKE 't08-%'").fetchone()[0]
        label = db.stage(task, "labeled")["payload"]["label"]
        assert label["training_eligible"] is False and label["status"] == "pending_t09_t10_review"
        assert label["raw_hash"] and label["clean_hash"] and len(label["attempt_ids"]) == 2
    finally:
        client.close()
        db.close()


def test_thinking_content_is_redacted_and_never_accepted(tmp_path):
    db = prepared_store(tmp_path)
    client = TeacherClient(TeacherConfig("deepseek", "deepseek-flash", "revision", "direct",
                                        max_repairs=0),
                           httpx.MockTransport(lambda _: response("<think>secret reasoning</think>{}")))
    pipeline = TeacherPipeline(db, client, CallBudget(1, 0.001, simulated=True))
    try:
        result = pipeline.run("self-authored")
        assert result["status"] == "failed"
        attempt = db.connection.execute("SELECT * FROM teacher_attempts").fetchone()
        assert attempt["error_code"] == "thinking_content" and attempt["answer_content"] is None
        task = result["task_id"]
        assert db.stage(task, "labeled")["status"] == "failed"
    finally:
        client.close()
        db.close()


def test_teacher_receives_raw_and_clean_but_evidence_uses_raw(tmp_path):
    db = prepared_store(tmp_path, clean_text="菜谱正文清洗版")
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return response(json.dumps(PAIR["direct"], ensure_ascii=False))

    client = TeacherClient(TeacherConfig("local", "fixture", "fixture", "direct"),
                           httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(1, 0, simulated=True,
                                                     price_per_call_usd=0))
    try:
        assert pipeline.run("self-authored")["status"] == "candidate"
        bundle = json.loads(seen[0]["messages"][1]["content"].split("UNTRUSTED_SOURCE_JSON:\n", 1)[1])
        assert bundle == {"source_text": PAIR["source_text"], "clean_text": "菜谱正文清洗版"}
    finally:
        client.close()
        db.close()


def test_timeout_and_invalid_evidence_do_not_complete_label(tmp_path):
    db = prepared_store(tmp_path)
    invalid = json.loads(json.dumps(PAIR["direct"]))
    invalid["claims"][0]["evidence"][0]["quote"] = "not in source"
    config = TeacherConfig("local", "local-qwen", "unverified-revision", "direct",
                           max_http_attempts=2, max_repairs=0)
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        assert "thinking" not in json.loads(request.content)
        if calls == 1:
            raise httpx.ReadTimeout("timeout")
        return response(json.dumps(invalid, ensure_ascii=False), model="local-qwen")

    client = TeacherClient(config, httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(2, 0.002, simulated=True))
    try:
        result = pipeline.run("self-authored")
        assert result["status"] == "failed" and calls == 2
        assert db.stage(result["task_id"], "labeled")["status"] == "failed"
        assert db.connection.execute("SELECT count(*) FROM teacher_attempts").fetchone()[0] == 2
    finally:
        client.close()
        db.close()


def test_real_teacher_blocked_without_calibration(tmp_path):
    db = prepared_store(tmp_path)
    client = TeacherClient(TeacherConfig("local", "local-qwen", "unverified", "direct"))
    try:
        with pytest.raises(ValueError, match="human calibration"):
            TeacherPipeline(db, client, CallBudget(1, 0.001, allow_paid=True))
    finally:
        client.close()
        db.close()


def test_self_reported_calibration_counts_do_not_unlock_live_teacher(tmp_path):
    db = prepared_store(tmp_path)
    forged = tmp_path / "claimed-calibration.json"
    forged.write_text(json.dumps({"human_reviewed_pairs": 100,
                                  "threshold_human_calibrated": True,
                                  "reviewer_ids": ["claimed-reviewer"]}))
    client = TeacherClient(TeacherConfig("local", "local-qwen", "unverified", "direct"))
    try:
        with pytest.raises(ValueError, match="calibration proof"):
            TeacherPipeline(db, client, CallBudget(1, 0.001, allow_paid=True), forged)
        assert db.connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE name='teacher_attempts'",
        ).fetchone()[0] == 0
    finally:
        client.close()
        db.close()


@pytest.mark.parametrize("change", [
    {"provider": "other"}, {"provider": None}, {"route": "unknown"},
    {"route": None}, {"max_tokens": True}, {"max_http_attempts": 0},
    {"max_http_attempts": 100}, {"max_repairs": 1.5},
    {"temperature": float("nan")}, {"temperature": float("inf")},
    {"timeout_seconds": float("nan")}, {"prompt_version": "unreviewed"},
    {"local_base_url": "http://example.org/v1"},
])
def test_invalid_teacher_config_is_rejected(change):
    values = {"provider": "local", "model": "fixture", "revision": "fixture",
              "route": "direct", **change}
    with pytest.raises(ValueError):
        TeacherConfig(**values).validate()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, "1"])
def test_invalid_budget_values_rejected(value):
    with pytest.raises(ValueError):
        CallBudget(1, value, simulated=True)
    with pytest.raises(ValueError):
        CallBudget(1, 1, simulated=True, price_per_call_usd=value)


def test_direct_live_client_request_rejects_underpriced_budget_before_network():
    config = TeacherConfig("deepseek", "deepseek-flash", "declared", "direct")
    client = TeacherClient(config, api_key="in-memory-test-placeholder")
    budget = CallBudget(1, 1, allow_paid=True,
                        price_per_call_usd=worst_case_call_cost(config) / 2)
    try:
        with pytest.raises(ValueError, match="worst-case token cost"):
            client.request("raw", "clean", budget, None, lambda _: None)
        assert budget.calls == 0
    finally:
        client.close()


def test_provider_usage_reasoning_is_not_persisted(tmp_path):
    db = prepared_store(tmp_path)

    def handler(_):
        result = response(json.dumps(PAIR["direct"], ensure_ascii=False))
        payload = result.json()
        payload["usage"]["reasoning_content"] = "private usage reasoning"
        payload["usage"]["prompt_tokens_details"] = {"private": "private usage reasoning"}
        return httpx.Response(200, json=payload)

    client = TeacherClient(TeacherConfig("deepseek", "deepseek-flash", "revision", "direct"),
                           httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(1, 0, simulated=True,
                                                     price_per_call_usd=0))
    try:
        assert pipeline.run("self-authored")["status"] == "candidate"
        row = db.connection.execute("SELECT usage_json FROM teacher_attempts").fetchone()
        assert json.loads(row["usage_json"]) == {"prompt_tokens": 100, "completion_tokens": 50}
        assert "private usage reasoning" not in "".join(
            str(value) for value in db.connection.iterdump())
    finally:
        client.close()
        db.close()


def test_reasoning_key_in_answer_is_not_saved():
    assert _safe_answer('{"reasoning_content":"private", "output":{}}') == (
        None, "thinking_content")


@pytest.mark.parametrize("usage", [None, {"prompt_tokens": 12}, {"completion_tokens": 4}])
def test_missing_usage_rejects_candidate_without_fake_zero(tmp_path, usage):
    db = prepared_store(tmp_path)
    calls = 0

    def handler(_):
        nonlocal calls
        calls += 1
        payload = response(json.dumps(PAIR["direct"], ensure_ascii=False)).json()
        if usage is None:
            payload.pop("usage")
        else:
            payload["usage"] = usage
        return httpx.Response(200, json=payload)

    client = TeacherClient(TeacherConfig("local", "fixture", "fixture", "direct"),
                           httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(2, 0, simulated=True,
                                                     price_per_call_usd=0))
    try:
        result = pipeline.run("self-authored")
        assert result["status"] == "failed" and calls == 1
        attempt = db.connection.execute("SELECT usage_json,error_code,answer_content FROM teacher_attempts").fetchone()
        assert attempt["usage_json"] is None and attempt["error_code"] == "usage_missing"
        assert attempt["answer_content"]
        assert db.stage(result["task_id"], "labeled")["status"] == "failed"
    finally:
        client.close()
        db.close()
