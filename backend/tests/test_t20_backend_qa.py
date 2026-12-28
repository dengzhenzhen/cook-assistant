"""Independent T20 Mock-only gates; no real release or model inference."""

import asyncio
import hashlib
import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from service.app import app
from service.config import get_settings
from service.deepseek import AIError
from service.local_provider import LocalInferenceError, LocalRecipeProvider, load_release
from service.schemas import Recipe


@pytest.fixture(autouse=True)
def distillation_source_path(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "finetuning/src"))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class _OwnedProcess:
    def __init__(self):
        self.returncode = None
        self.terminated = False

    def terminate(self):
        self.terminated = True

    async def wait(self):
        self.returncode = 0


def _owned_provider(tmp_path, transport):
    server, model = tmp_path / "llama-server", tmp_path / "model.gguf"
    server.write_bytes(b"self-authored executable")
    model.write_bytes(b"self-authored model")
    release = {"runtime_server": str(server), "runtime_server_sha256": _sha(server),
               "model_path": str(model), "evidence": {"model_gguf": {"sha256": _sha(model)}},
               "runtime_targets": {"context_tokens": 512, "threads": 2, "concurrency": 1},
               "runtime_startup_timeout": 0.01, "route": "direct"}
    provider = LocalRecipeProvider(endpoint="http://127.0.0.1:18080", release=release,
        tokenizer=_Tokenizer(), documents=[], aliases={}, index_config=None,
        routing_config=None, transport=transport)
    return provider, server, model


@pytest.mark.anyio
async def test_owned_server_pins_files_and_closes_after_authenticated_probe(
        tmp_path, monkeypatch):
    seen = []

    def response(request):
        seen.append(request)
        if request.url.path == "/health":
            return httpx.Response(200)
        assert request.headers["authorization"].startswith("Bearer ")
        return httpx.Response(200)

    local, server, model = _owned_provider(tmp_path, httpx.MockTransport(response))
    process = _OwnedProcess()
    spawned = []

    async def spawn(*args, **kwargs):
        spawned.append((args, kwargs))
        return process

    class UnauthorizedGuard:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def post(self, *_args, **_kwargs):
            return httpx.Response(401)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kwargs: UnauthorizedGuard())
    try:
        model.write_bytes(b"changed after evidence")
        with pytest.raises(ValueError, match="changed before startup"):
            await local.start()
        assert spawned == []
        model.write_bytes(b"self-authored model")
        await local.start()
        args, kwargs = spawned[0]
        assert args[:3] == (str(server), "--model", str(model))
        assert args[args.index("--host") + 1] == "127.0.0.1"
        assert args[args.index("--port") + 1] == "18080"
        assert args[args.index("-ngl") + 1] == "0"
        assert "--reasoning" in args and args[args.index("--reasoning") + 1] == "off"
        assert kwargs["env"]["HF_HUB_OFFLINE"] == "1"
        assert kwargs["env"]["TRANSFORMERS_OFFLINE"] == "1"
        assert seen[-1].headers["authorization"] == f"Bearer {kwargs['env']['LLAMA_API_KEY']}"
        process.returncode = 7
        with pytest.raises(LocalInferenceError, match="已退出"):
            await local.complete({"mode": "extract_text", "text": "自编"})
        process.returncode = None
    finally:
        await local.close()
    assert process.terminated and process.returncode == 0


@pytest.mark.anyio
async def test_owned_server_rejects_preexisting_unauthenticated_port_and_cleans_child(
        tmp_path, monkeypatch):
    local, _, _ = _owned_provider(tmp_path, httpx.MockTransport(
        lambda _request: httpx.Response(200)))
    process = _OwnedProcess()

    async def spawn(*_args, **_kwargs):
        return process

    class OpenPort:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def post(self, *_args, **_kwargs):
            return httpx.Response(200)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kwargs: OpenPort())
    try:
        with pytest.raises(RuntimeError, match="did not start"):
            await local.start()
    finally:
        await local.close()
    assert process.terminated and process.returncode == 0


def test_release_rejects_minimal_status_only_upstream_files(tmp_path):
    from recipe_distillation.metrics_provenance import rules_provenance
    from recipe_distillation.rag_routing import CONTEXT_PROMPT_SHA256

    evidence = {}
    names = ("t16_final_spec", "t16_final_matrix", "t16_final_assessment",
             "t16_validation_freeze", "t18_target_report",
             "t01_frozen_budget", "t13_index_manifest", "model_gguf",
             "tokenizer_config", "environment_lock", "catalog", "t14_routing_config")
    for name in names:
        path = tmp_path / name
        path.write_text("self-authored placeholder")
        evidence[name] = {"path": str(path), "sha256": _sha(path)}
    (tmp_path / "t16_final_spec").write_text(json.dumps({
        "version": "t16-ablation-1.0", "stage": "final", "runs": {}}))
    (tmp_path / "t16_final_matrix").write_text(json.dumps({}))
    (tmp_path / "t16_final_assessment").write_text(json.dumps({
        "version": "t16-ablation-1.0", "status": "HUMAN_DECISION_REQUIRED",
        "blockers": [], "candidate": "finetuned",
        "validation_report_sha256": "a" * 64, "final_report_sha256": "c" * 64}))
    (tmp_path / "t16_validation_freeze").write_text(json.dumps({
        "version": "t16-ablation-1.0", "candidate": "finetuned",
        "validation_report_sha256": "b" * 64, "freeze_sha256": "not-a-real-freeze"}))
    (tmp_path / "t18_target_report").write_text(json.dumps({
        "benchmark_version": "t18-cpu-1.1", "measurement_version": "t18-measure-1.1",
        "status": "REVIEW_REQUIRED_TARGET_MEASURED", "scope": "target_candidate",
        "summary": {"status": "INCOMPLETE", "total_attempts": 0, "groups": []},
        "model_sha256": evidence["model_gguf"]["sha256"]}))
    (tmp_path / "t01_frozen_budget").write_text(json.dumps({
        "status": "frozen_before_first_training"}))
    (tmp_path / "t13_index_manifest").write_text(json.dumps({
        "purpose": "runtime", "runtime_only": True}))
    for name in names:
        evidence[name]["sha256"] = _sha(tmp_path / name)
    release = tmp_path / "release.json"
    release.write_text(json.dumps({"version": "t20-release-1",
        "status": "approved_for_runtime", "route": "direct", "candidate": "finetuned",
        "reviewer_id": "SELF_AUTHORED_TEST_ONLY",
        "approval_statement": "SELF_AUTHORED_TEST_ONLY",
        "approved_at": "2026-11-30T08:00:00Z", "evidence": evidence,
        "rules_sha256": rules_provenance()["sha256"],
        "routing_prompt_sha256": CONTEXT_PROMPT_SHA256}))
    # Real T16/T18 producers require versions, bindings, four-arm quality and raw
    # measurement files; none exist in this self-authored fixture.
    with pytest.raises(ValueError, match="four groups"):
        load_release(release)


def test_target_report_rejects_claimed_success_with_zero_raw_attempts(tmp_path, monkeypatch):
    from recipe_distillation import t18_benchmark as benchmark
    from recipe_distillation.t18_measure import MEASUREMENT_VERSION

    server, model, budget, workload = (tmp_path / name for name in (
        "server", "model.gguf", "budget.json", "workload.jsonl"))
    for path in (server, model, budget):
        path.write_bytes(b"self-authored fixture")
    workload.write_text(json.dumps({"id": "self-authored-1", "input_bucket": "short",
        "output_bucket": "short", "prompt": "自编", "minimum_input_tokens": 1,
        "maximum_input_tokens": 100, "minimum_output_tokens": 1,
        "maximum_output_tokens": 32}) + "\n")
    config = benchmark.BenchmarkConfig.model_validate({
        "scope": "target_candidate", "server": str(server), "server_sha256": _sha(server),
        "llama_cpp_source": str(tmp_path), "llama_cpp_revision": "a" * 40,
        "model": str(model), "model_sha256": _sha(model), "workload": str(workload),
        "profiles": [{"threads": 1, "context_tokens": 512, "max_output_tokens": 32}],
        "trials_per_cell": 30, "budget_file": str(budget)})
    # Only the unavailable external T01/T17 target gate is supplied by this fixture.
    gate = {"targets": {"self-authored": True}}
    monkeypatch.setattr(benchmark, "_target_gate", lambda *_args: gate)
    _, workload_sha = benchmark._workload(workload, require_output_upper=True)
    code = {"measure": _sha(benchmark.Path(benchmark.__file__).with_name("t18_measure.py")),
            "benchmark": _sha(benchmark.Path(benchmark.__file__))}
    raw, warmup = tmp_path / "raw.jsonl", tmp_path / "warmup.jsonl"
    raw.write_text("")
    warmup.write_text("")
    report = tmp_path / "manifest.json"
    report.write_text(json.dumps({
        "benchmark_version": benchmark.BENCHMARK_VERSION,
        "measurement_version": MEASUREMENT_VERSION,
        "status": "REVIEW_REQUIRED_TARGET_MEASURED", "scope": "target_candidate",
        "config": config.model_dump(mode="json"), "model_sha256": _sha(model),
        "server_sha256": _sha(server), "llama_cpp_revision": "a" * 40,
        "measurement_code_sha256": code, "workload_sha256": workload_sha,
        "workload_count": 1, "projected_attempts": 300,
        "hardware": {"self-authored": True}, "target_gate": gate,
        "files": {name: {"sha256": _sha(path), "count": 0}
                  for name, path in (("raw.jsonl", raw), ("warmup.jsonl", warmup))},
        "summary": {"status": "COMPLETE", "total_attempts": 300}}))
    with pytest.raises(ValueError, match="omitted planned attempts"):
        benchmark.verify_target_report(report, budget, model)


class _Tokenizer:
    def apply_chat_template(self, messages, **_kwargs):
        return "<self-authored>" + json.dumps(messages)


@pytest.mark.anyio
async def test_local_total_deadline_includes_queue_wait_and_http(monkeypatch):
    monkeypatch.setattr("recipe_distillation.rag_routing.route_request",
                        lambda *_args: {"terminal_result": None,
                            "messages": [{"role": "user", "content": "自编"}],
                            "source_text": "自编", "used_sources": [], "state": "ready"})

    async def respond(request):
        await asyncio.sleep(0.6)
        prompt = json.loads(request.content)["prompt"]
        return httpx.Response(200, json={"prompt": prompt, "stop": True,
            "content": json.dumps({"contract_version": "1.0",
                "status": "insufficient_information", "error_code": "incomplete_source",
                "message": "自编资料不足"})})

    local = LocalRecipeProvider(endpoint="http://127.0.0.1:8080",
        release={"route": "direct"}, tokenizer=_Tokenizer(), documents=[], aliases={},
        index_config=None, routing_config=None, timeout_seconds=1,
        transport=httpx.MockTransport(respond))
    try:
        await local.semaphore.acquire()
        task = asyncio.create_task(local.complete({"mode": "extract_text", "text": "自编"}))
        await asyncio.sleep(0.6)
        local.semaphore.release()
        with pytest.raises(LocalInferenceError, match="超时"):
            await task
    finally:
        await local.close()


def _wait_for_job(client, job_id):
    for _ in range(100):
        result = client.get("/api/v1/import-jobs/" + job_id).json()
        if result["status"] not in ("pending", "running"):
            return result
        time.sleep(0.01)
    raise AssertionError("self-authored import job did not finish")


def test_local_cache_versions_and_confirmed_continuous_recipe_reaches_scheduler(
        tmp_path, monkeypatch):
    monkeypatch.setenv("COOK_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/local.db")
    monkeypatch.setenv("COOK_ALLOW_DEVELOPMENT_LOGIN", "true")
    get_settings.cache_clear()

    class FakeLocal:
        def __init__(self):
            self.release = {"release_sha256": "self-authored-release-v1", "route": "direct",
                            "evidence": {"model_gguf": {"sha256": "self-authored-model"},
                            "t13_index_manifest": {"sha256": "self-authored-index"}}}
            self.calls = 0

        async def close(self):
            pass

        async def complete(self, _request):
            self.calls += 1
            recipe = Recipe.model_validate({"recipe_id": "self-authored-recipe",
                "name": "自编菜", "confirmed": False, "source_type": "text",
                "estimated_fields": ["tasks[0].duration_seconds"], "tasks": [
                    {"id": "prep", "recipe_id": "self-authored-recipe", "name": "备料",
                     "duration_seconds": 30},
                    {"id": "cook", "recipe_id": "self-authored-recipe", "name": "炒制",
                     "duration_seconds": 60, "dependencies": ["prep"]}],
                "continuous_groups": [{"task_ids": ["prep", "cook"],
                                       "max_gap_seconds": 0}]})
            return {"recipe": recipe, "result": {"contract_version": "1.0"},
                    "used_sources": [{"source_id": "self-authored-source", "source_version": 1}],
                    "usage": None}

    fake = FakeLocal()
    try:
        with TestClient(app) as client:
            settings = client.app.state.settings
            settings.ai_provider = "local"
            client.app.state.local_provider = fake
            client.app.state.import_worker.local_provider = fake
            payload = {"text": "自编菜，先备料后炒制", "mode": "extract_text"}
            first = client.post("/api/v1/recipes/import/text", json=payload)
            assert first.status_code == 202
            job = _wait_for_job(client, first.json()["job_id"])
            assert job["status"] == "completed" and fake.calls == 1
            assert job["recipe"]["confirmed"] is False
            assert job["used_sources"][0]["source_version"] == 1
            cached = client.post("/api/v1/recipes/import/text", json=payload)
            assert cached.json()["job_id"] == first.json()["job_id"] and fake.calls == 1
            fake.release["release_sha256"] = "self-authored-release-v2"
            revised = client.post("/api/v1/recipes/import/text", json=payload)
            assert revised.json()["job_id"] != first.json()["job_id"]
            assert _wait_for_job(client, revised.json()["job_id"])["status"] == "completed"
            assert fake.calls == 2
            created = client.post("/api/v1/recipes", json=job["recipe"])
            assert created.status_code == 201
            confirmed = {**created.json(), "confirmed": True}
            saved = client.put("/api/v1/recipes/self-authored-recipe", json=confirmed)
            assert saved.status_code == 200
            kitchen = client.get("/api/v1/kitchens/default").json()
            plan = client.post("/api/v1/plans/from-recipes", json={
                "recipe_ids": ["self-authored-recipe"], "kitchen_id": kitchen["kitchen_id"]})
            assert plan.status_code == 200, plan.text
            assert plan.json()["request"]["continuous_groups"] == job["recipe"][
                "continuous_groups"]
            assert client.get("/api/v1/recipes/self-authored-recipe").json()[
                "estimated_fields"] == ["tasks[0].duration_seconds"]
    finally:
        get_settings.cache_clear()


def test_cloud_fallback_failure_keeps_failure_code_and_route(tmp_path, monkeypatch):
    monkeypatch.setenv("COOK_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/local.db")
    monkeypatch.setenv("COOK_ALLOW_DEVELOPMENT_LOGIN", "true")
    get_settings.cache_clear()

    class FailingLocal:
        release = {"release_sha256": "self-authored-release", "route": "direct",
                   "evidence": {"model_gguf": {"sha256": "self-authored-model"},
                   "t13_index_manifest": {"sha256": "self-authored-index"}}}

        async def close(self):
            pass

        async def complete(self, _request):
            raise LocalInferenceError("timeout", "自编本地超时")

    async def failed_cloud(*_args, **_kwargs):
        raise AIError("自编云回退失败")

    monkeypatch.setattr("service.imports.complete", failed_cloud)
    try:
        with TestClient(app) as client:
            settings = client.app.state.settings
            settings.ai_provider = "local"
            settings.cloud_fallback_enabled = True
            settings.deepseek_api_key = SecretStr("TEST_ONLY_NO_LIVE_KEY")
            client.app.state.local_provider = FailingLocal()
            client.app.state.import_worker.local_provider = client.app.state.local_provider
            response = client.post("/api/v1/recipes/import/text", json={
                "text": "自编菜，先备料后炒制", "mode": "extract_text"})
            assert response.status_code == 202
            job = _wait_for_job(client, response.json()["job_id"])
            assert job["status"] == "failed" and job["recipe"] is None
            assert isinstance(job["error_code"], str) and job["error_code"]
            assert "fallback" in job["error_code"]
            assert job["fallback_reason"] == "timeout"
    finally:
        get_settings.cache_clear()


def test_local_failure_with_default_fallback_off_never_calls_cloud(tmp_path, monkeypatch):
    monkeypatch.setenv("COOK_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/local.db")
    monkeypatch.setenv("COOK_ALLOW_DEVELOPMENT_LOGIN", "true")
    get_settings.cache_clear()

    class FailingLocal:
        release = {"release_sha256": "self-authored-release", "route": "direct",
                   "evidence": {"model_gguf": {"sha256": "self-authored-model"},
                   "t13_index_manifest": {"sha256": "self-authored-index"}}}

        async def close(self):
            pass

        async def complete(self, _request):
            raise LocalInferenceError("timeout", "自编本地超时")

    cloud_calls = []

    async def forbidden_cloud(*_args, **_kwargs):
        cloud_calls.append(True)
        raise AssertionError("default local mode attempted cloud fallback")

    monkeypatch.setattr("service.imports.complete", forbidden_cloud)
    try:
        with TestClient(app) as client:
            settings = client.app.state.settings
            settings.ai_provider = "local"
            settings.cloud_fallback_enabled = False
            settings.deepseek_api_key = SecretStr("TEST_ONLY_NO_LIVE_KEY")
            client.app.state.local_provider = FailingLocal()
            client.app.state.import_worker.local_provider = client.app.state.local_provider
            response = client.post("/api/v1/recipes/import/text", json={
                "text": "自编菜，先备料后炒制", "mode": "extract_text"})
            assert response.status_code == 202
            job = _wait_for_job(client, response.json()["job_id"])
            assert job["status"] == "failed" and job["error_code"] == "timeout"
            assert job["recipe"] is None and cloud_calls == []
    finally:
        get_settings.cache_clear()
