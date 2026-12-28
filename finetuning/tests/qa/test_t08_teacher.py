"""Independent local-only T08 candidate and archival checks."""

import hashlib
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
    worst_case_call_cost,
)

PAIR = json.loads((Path(__file__).resolve().parents[2] / "examples/t07_pair.json").read_text())


def prepared_store(tmp_path: Path) -> DataStore:
    store = DataStore(tmp_path / "teacher.sqlite")
    source = SourceInput(
        source_id="self-authored", family_id="self-authored",
        url="https://example.org/self-authored",
        fetched_at=datetime.now(timezone.utc), license_basis="self-authored fixture",
        raw_text=PAIR["source_text"],
    )
    version, _ = store.import_source(source)
    task = store.create_task(source.source_id, version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
    assert store.claim_stage(task, "clean")
    store.complete_stage(task, "clean", {"text": PAIR["source_text"]})
    return store


def answer(route: str, *, usage=None, reasoning=None) -> httpx.Response:
    return httpx.Response(200, json={
        "model": "actual-provider-tag", "choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(PAIR[route], ensure_ascii=False),
            "reasoning_content": reasoning,
        }}],
        "usage": usage or {"prompt_tokens": 100, "completion_tokens": 50},
    })


@pytest.mark.parametrize("route", ["direct", "layered"])
def test_mock_candidate_preserves_provenance_usage_and_no_approval(tmp_path: Path, route: str):
    store = prepared_store(tmp_path)
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return answer(route, reasoning="private chain of thought")

    client = TeacherClient(
        TeacherConfig("deepseek", "deepseek-flash", "declared-revision", route),
        httpx.MockTransport(handler),
    )
    budget = CallBudget(1, 0.001, simulated=True)
    try:
        result = TeacherPipeline(store, client, budget).run("self-authored")
        assert result["status"] == "candidate" and result["mode"] == "SIMULATED"
        assert requests[0]["thinking"] == {"type": "disabled"}
        bundle = json.loads(requests[0]["messages"][1]["content"].split(
            "UNTRUSTED_SOURCE_JSON:\n", 1,
        )[1])
        assert bundle == {"source_text": PAIR["source_text"], "clean_text": PAIR["source_text"]}
        stage = store.stage(result["task_id"], "labeled")
        label = stage["payload"]["label"]
        assert label["provider_mode"] == "SIMULATED"
        assert label["training_eligible"] is False
        assert label["status"] == "pending_t09_t10_review"
        assert label["raw_hash"] == hashlib.sha256(PAIR["source_text"].encode()).hexdigest()
        assert label["clean_hash"] == label["raw_hash"]
        assert label["model_revision"] == "declared-revision"
        assert label["response_model"] == "actual-provider-tag"
        assert label["usage"] == {"input_token_count": 100, "output_token_count": 50}
        assert label["sampling"] == {"temperature": 0, "max_tokens": 2048}
        assert len(label["attempt_ids"]) == 1
        assert stage["payload"]["evidence"]
        assert not store.connection.execute(
            "SELECT 1 FROM stages WHERE task_id=? AND layer='reviewed'", (result["task_id"],)
        ).fetchone()
        assert "private chain of thought" not in "\n".join(
            row[0] for row in store.connection.execute(
                "SELECT answer_content FROM teacher_attempts WHERE answer_content IS NOT NULL"
            )
        )
        assert TeacherPipeline(store, client, CallBudget(1, 0.001, simulated=True)).run(
            "self-authored",
        )["status"] == "candidate_cached"
        assert len(requests) == 1
    finally:
        client.close()
        store.close()


def test_reasoning_in_usage_metadata_is_not_archived(tmp_path: Path):
    store = prepared_store(tmp_path)
    usage = {"prompt_tokens": 100, "completion_tokens": 50,
             "reasoning_content": "private chain of thought"}
    client = TeacherClient(
        TeacherConfig("deepseek", "deepseek-flash", "revision", "direct"),
        httpx.MockTransport(lambda _: answer("direct", usage=usage)),
    )
    try:
        result = TeacherPipeline(store, client, CallBudget(1, 0.001, simulated=True)).run(
            "self-authored",
        )
        assert result["status"] == "candidate"
        archived = store.connection.execute("SELECT usage_json FROM teacher_attempts").fetchone()[0]
        assert json.loads(archived) == {"prompt_tokens": 100, "completion_tokens": 50}
        assert "private chain of thought" not in archived
        assert "private chain of thought" not in "".join(
            str(value) for value in store.connection.iterdump()
        )
    finally:
        client.close()
        store.close()


def test_reasoning_key_in_answer_is_rejected_without_archiving_text(tmp_path: Path):
    store = prepared_store(tmp_path)
    secret = "private answer reasoning"
    client = TeacherClient(
        TeacherConfig("deepseek", "deepseek-flash", "revision", "direct", max_repairs=0),
        httpx.MockTransport(lambda _: httpx.Response(200, json={
            "model": "actual-provider-tag", "choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps({"reasoning_content": secret, "output": PAIR["direct"]}),
            }}], "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        })),
    )
    try:
        result = TeacherPipeline(store, client, CallBudget(1, 0.001, simulated=True)).run(
            "self-authored",
        )
        assert result["status"] == "failed"
        attempt = store.connection.execute(
            "SELECT error_code,answer_content FROM teacher_attempts"
        ).fetchone()
        assert attempt["error_code"] == "thinking_content"
        assert attempt["answer_content"] is None
        assert secret not in "".join(str(value) for value in store.connection.iterdump())
    finally:
        client.close()
        store.close()


def test_declared_count_without_review_records_does_not_unlock_live_teacher(tmp_path: Path):
    store = prepared_store(tmp_path)
    manifest = tmp_path / "unsupported-calibration.json"
    manifest.write_text(json.dumps({
        "human_reviewed_pairs": 100,
        "threshold_human_calibrated": True,
        "reviewer_ids": ["claimed-reviewer"],
    }))

    class LocalTransport(httpx.BaseTransport):
        def handle_request(self, request):
            raise AssertionError("no request expected during calibration gate")

    client = TeacherClient(
        TeacherConfig("local", "fixture", "unverified", "direct"),
        LocalTransport(),
    )
    try:
        with pytest.raises(ValueError, match="human calibration"):
            TeacherPipeline(store, client, CallBudget(1, 1, allow_paid=True,
                                                       price_per_call_usd=0), manifest)
    finally:
        client.close()
        store.close()


def test_timeout_failure_recovers_with_new_attempt_and_keeps_failed_audit(tmp_path: Path):
    store = prepared_store(tmp_path)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if len(calls) == 1:
            raise httpx.ReadTimeout("local timeout")
        return answer("direct")

    config = TeacherConfig("local", "fixture", "revision-one", "direct",
                           max_http_attempts=1, max_repairs=0)
    client = TeacherClient(config, httpx.MockTransport(handler))
    try:
        first = TeacherPipeline(store, client, CallBudget(1, 0, simulated=True,
                                                          price_per_call_usd=0)).run("self-authored")
        assert first["status"] == "failed"
        assert store.stage(first["task_id"], "labeled")["status"] == "failed"
        second = TeacherPipeline(store, client, CallBudget(1, 0, simulated=True,
                                                           price_per_call_usd=0)).run("self-authored")
        assert second["status"] == "candidate" and second["task_id"] == first["task_id"]
        rows = list(store.connection.execute(
            "SELECT error_code,request_kind,usage_json FROM teacher_attempts ORDER BY id"
        ))
        assert len(calls) == len(rows) == 2
        assert rows[0]["error_code"] == "timeout" and rows[0]["usage_json"] is None
        assert rows[1]["error_code"] is None and rows[1]["usage_json"] is not None
        assert store.stage(second["task_id"], "labeled")["payload"]["label"]["attempt_ids"]
    finally:
        client.close()
        store.close()


def test_revision_change_creates_separate_candidate_cache_key(tmp_path: Path):
    store = prepared_store(tmp_path)
    calls = []
    try:
        task_ids = []
        for revision in ("revision-one", "revision-two"):
            client = TeacherClient(
                TeacherConfig("local", "fixture", revision, "layered"),
                httpx.MockTransport(lambda request: (
                    calls.append(request.url.path), answer("layered")
                )[1]),
            )
            try:
                result = TeacherPipeline(store, client, CallBudget(1, 0, simulated=True,
                                                                    price_per_call_usd=0)).run(
                    "self-authored",
                )
                assert result["status"] == "candidate"
                task_ids.append(result["task_id"])
            finally:
                client.close()
        assert len(set(task_ids)) == 2 and len(calls) == 2
    finally:
        store.close()


def test_live_teacher_rejects_simulated_or_underpriced_budget_before_http():
    requests = []

    class LocalTransport(httpx.BaseTransport):
        def handle_request(self, request):
            requests.append(request.url.path)
            return answer("direct")

    config = TeacherConfig("deepseek", "deepseek-flash", "revision", "direct")
    client = TeacherClient(config, LocalTransport(), api_key="fake")
    try:
        simulated = CallBudget(1, 0, simulated=True)
        with pytest.raises(ValueError, match="modes differ"):
            client.request("raw", "clean", simulated, None, lambda _: None)
        underpriced = CallBudget(
            1, 1, allow_paid=True,
            price_per_call_usd=worst_case_call_cost(config) - 1e-8,
        )
        with pytest.raises(ValueError, match="peak worst-case token cost"):
            client.request("raw", "clean", underpriced, None, lambda _: None)
        assert requests == []
        assert simulated.calls == underpriced.calls == 0
    finally:
        client.close()


@pytest.mark.parametrize("usage,error_code", [
    (None, "usage_missing"), ({}, "usage_missing"),
    ({"prompt_tokens": 3}, "usage_missing"),
    ({"completion_tokens": 2}, "usage_missing"),
    ({"prompt_tokens": "3", "completion_tokens": 2}, "invalid_response_shape"),
])
def test_missing_or_invalid_usage_cannot_produce_candidate(tmp_path: Path, usage, error_code):
    store = prepared_store(tmp_path)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        payload = {"model": "fixture", "choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(PAIR["direct"], ensure_ascii=False),
        }}]}
        if usage is not None:
            payload["usage"] = usage
        return httpx.Response(200, json=payload)

    client = TeacherClient(
        TeacherConfig("local", "fixture", "revision", "direct"),
        httpx.MockTransport(handler),
    )
    try:
        result = TeacherPipeline(store, client, CallBudget(1, 0, simulated=True,
                                                            price_per_call_usd=0)).run(
            "self-authored",
        )
        assert result["status"] == "failed"
        assert calls == ["/v1/chat/completions"]
        assert store.stage(result["task_id"], "labeled")["status"] == "failed"
        row = store.connection.execute(
            "SELECT usage_json,error_code,answer_content FROM teacher_attempts"
        ).fetchone()
        assert row["usage_json"] is None and row["error_code"] == error_code
        assert row["answer_content"]
    finally:
        client.close()
        store.close()


@pytest.mark.parametrize("url", [
    "http://example.org/v1", "https://127.0.0.1/v1",
    "http://localhost.evil.org/v1", "http://127.0.0.1/v1?secret=x",
    "http://user:pass@127.0.0.1/v1", "http://127.0.0.1/other",
])
def test_local_teacher_url_requires_loopback_v1(url):
    with pytest.raises(ValueError, match="loopback HTTP origin"):
        TeacherConfig("local", "fixture", "revision", "direct", local_base_url=url).validate()
