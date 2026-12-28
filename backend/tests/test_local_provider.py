"""Self-authored T20 local transport and service wiring fixtures; no model or paid call."""

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from service.app import app
from service.config import get_settings
from service.local_provider import LocalInferenceError, LocalRecipeProvider, _loopback_url, _validate_runtime_limits, load_release
from service.schemas import Recipe


@pytest.fixture
def distillation_path(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "finetuning/src"))


class FakeTokenizer:
    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt, enable_thinking):
        assert tokenize is False and add_generation_prompt and enable_thinking is False
        return "<chat>" + json.dumps(messages, ensure_ascii=False)


def routed(text):
    return {"terminal_result": None, "messages": [{"role": "user", "content": text}],
            "source_text": text, "used_sources": [], "state": "ready"}


def provider(transport):
    return LocalRecipeProvider(endpoint="http://127.0.0.1:8080",
                               release={"route": "direct"}, tokenizer=FakeTokenizer(),
                               documents=[], aliases={}, index_config=None, routing_config=None,
                               transport=transport)


def test_release_gate_and_loopback_fail_closed(tmp_path):
    with pytest.raises(ValueError, match="numeric loopback"):
        _loopback_url("https://example.org")
    with pytest.raises(ValueError, match="plain loopback"):
        _loopback_url("http://127.0.0.1:8080/redirect")
    path = tmp_path / "release.json"
    path.write_text(json.dumps({"version": "t20-release-1", "status": "approved_for_runtime"}))
    with pytest.raises(ValueError, match="incomplete"):
        load_release(path)


@pytest.mark.anyio
async def test_local_completion_uses_nonthinking_prompt_and_t01_non_success(monkeypatch, distillation_path):
    monkeypatch.setattr("recipe_distillation.rag_routing.route_request",
                        lambda request, route, *args: routed(request["text"]))
    seen = []

    def respond(request):
        payload = json.loads(request.content)
        seen.append(payload)
        answer = {"contract_version": "1.0", "status": "insufficient_information", "error_code": "incomplete_source",
                  "message": "原文缺步骤"}
        return httpx.Response(200, json={"prompt": payload["prompt"], "stop": True,
                                         "content": json.dumps(answer)})

    local = provider(httpx.MockTransport(respond))
    try:
        result = await local.complete({"mode": "extract_text", "text": "鸡蛋2个"})
        assert result["result"]["status"] == "insufficient_information"
        assert result["recipe"] is None
        assert seen[0]["stream"] is False and seen[0]["temperature"] == 0
        assert "鸡蛋2个" in seen[0]["prompt"]
    finally:
        await local.close()


@pytest.mark.anyio
async def test_local_t07_recipe_passes_existing_recipe_and_semantic_boundary(monkeypatch, distillation_path):
    case = json.loads((Path(__file__).resolve().parents[2] / "finetuning/examples/t07_pair.json").read_text())
    monkeypatch.setattr("recipe_distillation.rag_routing.route_request",
                        lambda request, route, *args: routed(request["text"]))
    monkeypatch.setattr("recipe_distillation.semantic_validation.validate_candidate",
                        lambda *args, **kwargs: {"status": "semantic_pass", "feasibility": "feasible"})

    def respond(request):
        prompt = json.loads(request.content)["prompt"]
        return httpx.Response(200, json={"prompt": prompt, "stop": True,
                                         "content": json.dumps(case["direct"], ensure_ascii=False)})

    local = provider(httpx.MockTransport(respond))
    try:
        result = await local.complete({"mode": "extract_text", "text": case["source_text"]})
        assert isinstance(result["recipe"], Recipe)
        assert result["recipe"].confirmed is False
        assert result["recipe"].model_dump(mode="json") == case["expected_recipe"]
    finally:
        await local.close()


@pytest.mark.anyio
async def test_local_prompt_mismatch_and_timeout_never_return_recipe(monkeypatch, distillation_path):
    monkeypatch.setattr("recipe_distillation.rag_routing.route_request",
                        lambda request, route, *args: routed(request["text"]))
    local = provider(httpx.MockTransport(lambda _request: httpx.Response(200, json={
        "prompt": "different", "stop": True, "content": "{}"})))
    try:
        with pytest.raises(LocalInferenceError) as error:
            await local.complete({"mode": "extract_text", "text": "鸡蛋2个，煎两分钟"})
        assert error.value.code == "validation_failed"
    finally:
        await local.close()


def test_service_local_import_keeps_draft_and_source_versions(tmp_path, monkeypatch):
    monkeypatch.setenv("COOK_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/local.db")
    monkeypatch.setenv("COOK_ALLOW_DEVELOPMENT_LOGIN", "true")
    get_settings.cache_clear()

    class FakeLocal:
        release = {"release_sha256": "release-v1", "route": "direct", "evidence": {
            "model_gguf": {"sha256": "model-v1"},
            "t13_index_manifest": {"sha256": "index-v1"}}}

        async def close(self):
            pass

        async def complete(self, _request):
            recipe = Recipe.model_validate({"recipe_id": "recipe", "name": "鸡蛋", "confirmed": False,
                "source_type": "text", "tasks": [{"id": "step", "recipe_id": "recipe",
                "name": "煎鸡蛋", "duration_seconds": 120}]})
            return {"recipe": recipe, "result": {"contract_version": "1.0"},
                    "used_sources": [{"source_id": "reviewed", "source_version": 2}], "usage": None}

    with TestClient(app) as client:
        settings = client.app.state.settings
        settings.ai_provider = "local"
        client.app.state.local_provider = FakeLocal()
        client.app.state.import_worker.local_provider = client.app.state.local_provider
        response = client.post("/api/v1/recipes/import/text", json={
            "text": "鸡蛋2个，煎2分钟", "mode": "extract_text"})
        assert response.status_code == 202, response.text
        for _ in range(100):
            result = client.get("/api/v1/import-jobs/" + response.json()["job_id"]).json()
            if result["status"] != "pending":
                if result["status"] != "running":
                    break
            time.sleep(.01)
        assert result["status"] == "completed", result
        assert result["recipe"]["confirmed"] is False
        assert result["used_sources"] == [{"source_id": "reviewed", "source_version": 2}]
    get_settings.cache_clear()


@pytest.mark.anyio
async def test_local_queue_and_http_share_timeout(monkeypatch, distillation_path):
    monkeypatch.setattr("recipe_distillation.rag_routing.route_request",
                        lambda request, route, *args: routed(request["text"]))
    entered = asyncio.Event()
    wait_for = asyncio.wait_for
    budgets = []

    async def record_budget(awaitable, *, timeout):
        budgets.append(timeout)
        return await wait_for(awaitable, timeout=timeout)

    monkeypatch.setattr(asyncio, "wait_for", record_budget)

    async def respond(_request):
        entered.set()
        await asyncio.Event().wait()

    local = provider(httpx.MockTransport(respond))
    local.timeout_seconds = 0.25
    await local.semaphore.acquire()

    async def release():
        await asyncio.sleep(0.10)
        local.semaphore.release()

    release_task = asyncio.create_task(release())
    try:
        with pytest.raises(LocalInferenceError) as error:
            await local.complete({"mode": "extract_text", "text": "鸡蛋2个"})
        assert error.value.code == "timeout"
        assert entered.is_set()
        assert budgets[0] == 0.25 and 0 < budgets[1] < budgets[0]
        assert not local.semaphore.locked()
    finally:
        await release_task
        await local.close()


def test_local_runtime_limits_must_match_frozen_profile():
    settings = SimpleNamespace(local_timeout_seconds=1, local_max_concurrency=2,
                               local_max_output_tokens=128)
    routing = SimpleNamespace(max_prompt_tokens=256)
    targets = {"timeout_ms": 1000, "concurrency": 2, "output_tokens": 128,
               "input_tokens": 256, "context_tokens": 384}
    _validate_runtime_limits(settings, routing, targets)
    settings.local_max_concurrency = 3
    with pytest.raises(ValueError, match="frozen T18 profile"):
        _validate_runtime_limits(settings, routing, targets)


def test_local_startup_failure_disposes_engine(tmp_path, monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncEngine

    disposed = []
    original_dispose = AsyncEngine.dispose

    async def dispose(engine, *args, **kwargs):
        disposed.append(engine)
        return await original_dispose(engine, *args, **kwargs)

    async def fail_to_start(_settings):
        raise RuntimeError("self-authored startup failure")

    monkeypatch.setenv("COOK_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/startup.db")
    monkeypatch.setenv("COOK_ALLOW_DEVELOPMENT_LOGIN", "true")
    monkeypatch.setenv("COOK_AI_PROVIDER", "local")
    monkeypatch.setattr(AsyncEngine, "dispose", dispose)
    monkeypatch.setattr("service.lifecycle.build_local_provider", fail_to_start)
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="self-authored startup failure"), TestClient(app):
            pytest.fail("the application started without its local provider")
        assert len(disposed) == 1
    finally:
        get_settings.cache_clear()


@pytest.mark.anyio
@pytest.mark.parametrize("outer", [True, False])
@pytest.mark.parametrize("fragment", [
    '"continuous_groups":[],"continuous_groups":[]',
    r'"nested":[{"key":1,"\u006bey":2}]',
    '"temperature":NaN', '"temperature":Infinity', '"temperature":-Infinity',
    '"nested":[1e9999]', '"nested":[-1e9999]',
])
async def test_local_completion_rejects_ambiguous_json_before_validation(
    monkeypatch, distillation_path, outer, fragment,
):
    monkeypatch.setattr("recipe_distillation.rag_routing.route_request",
                        lambda request, route, *args: routed(request["text"]))

    def respond(request):
        answer = json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                             "error_code": "incomplete_source", "message": "原文缺步骤"})
        if not outer:
            answer = answer[:-1] + "," + fragment + "}"
        body = json.dumps({"prompt": json.loads(request.content)["prompt"],
                           "stop": True, "content": answer})
        if outer:
            body = body[:-1] + "," + fragment + "}"
        return httpx.Response(200, content=body)

    local = provider(httpx.MockTransport(respond))
    try:
        with pytest.raises(LocalInferenceError) as caught:
            await local.complete({"mode": "extract_text", "text": "鸡蛋2个"})
        assert caught.value.code == "validation_failed"
        assert caught.value.status == "needs_human_review"
        assert str(caught.value.__cause__) in {
            "duplicate local completion key", "non-finite local completion number",
        }
    finally:
        await local.close()


def test_local_completion_allows_repeated_keys_in_separate_objects_and_finite_numbers():
    from service.local_provider import _strict_completion_json

    raw = b'{"tasks":[{"id":1,"value":1.5},{"id":2,"value":-2e2}]}'
    assert _strict_completion_json(raw) == json.loads(raw)
