"""T21 shadow/canary service wiring with self-authored in-memory providers only."""

import asyncio
import hashlib
import json
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from service.app import app
from service.config import get_settings
from service.imports import ImportWorker
from service.rollout_monitor import RolloutStore, recipe_digest
from service.schemas import Recipe


@pytest.fixture(autouse=True)
def isolate_cloud_credentials(monkeypatch):
    monkeypatch.setenv("COOK_DEEPSEEK_API_KEY", "")


def _release_for_local_bucket():
    for index in range(1000):
        release = f"{index:064x}"
        principal = hashlib.sha256((release + "local-developer").encode()).hexdigest()
        if int(hashlib.sha256((release + principal).encode()).hexdigest(), 16) % 100 < 10:
            return release
    raise AssertionError("no test bucket")


def _wait_job(client, job_id):
    for _ in range(150):
        item = client.get("/api/v1/import-jobs/" + job_id).json()
        if item["status"] in {"completed", "failed"}:
            return item
        time.sleep(.01)
    raise AssertionError("import job did not finish")


def test_shadow_control_then_simulated_canary_use_actual_import_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("COOK_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/service.db")
    monkeypatch.setenv("COOK_ALLOW_DEVELOPMENT_LOGIN", "true")
    monkeypatch.setenv("COOK_ROLLOUT_DATABASE", str(tmp_path / "rollout.sqlite"))
    get_settings.cache_clear()
    model_calls = []
    cloud_calls = []

    class FakeLocal:
        release = {"release_sha256": "release-fixture", "route": "direct", "evidence": {
            "model_gguf": {"sha256": "model-fixture"},
            "t13_index_manifest": {"sha256": "index-fixture"}}}

        async def complete(self, request):
            model_calls.append(request["text"])
            recipe = Recipe.model_validate({"recipe_id": "local-recipe", "name": "鸡蛋",
                "confirmed": False, "source_type": "text", "tasks": [{"id": "cook",
                "recipe_id": "local-recipe", "name": "煎鸡蛋", "duration_seconds": 120}]})
            return {"recipe": recipe, "result": {"contract_version": "1.0"},
                    "used_sources": [], "usage": None}

        async def close(self):
            return None

    async def fake_cloud(_settings, text, _images=None):
        cloud_calls.append(text)
        return json.dumps({"name": "鸡蛋", "servings": 2,
            "ingredients": [{"name": "鸡蛋", "quantity": "2", "unit": "个"}],
            "tasks": [{"id": "cook", "recipe_id": "recipe", "name": "煎鸡蛋",
                       "duration_seconds": 120}]}), {"prompt_tokens": 2, "completion_tokens": 2}

    monkeypatch.setattr("service.imports.complete", fake_cloud)
    release = _release_for_local_bucket()

    async def fake_build_local(_settings):
        provider = FakeLocal()
        provider.release = {**provider.release, "release_sha256": release}
        return provider

    monkeypatch.setattr("service.lifecycle.build_local_provider", fake_build_local)
    store = RolloutStore(tmp_path / "rollout.sqlite")
    store.initialize(release_sha=release, prior_release_sha="f" * 64, phase="shadow")
    store.configure_guard({"version": "t21-guard-1", "scope": "SIMULATED_FIXTURE",
                           "target_profile_sha256": "e" * 64, "min_terminal": 1,
                           "min_auto_pass_rate": 0, "max_fallback_rate": 1,
                           "max_timeout_rate": 1, "max_p95_end_to_end_ms": 100000})
    try:
        with TestClient(app) as client:
            settings = client.app.state.settings
            settings.deepseek_api_key = SecretStr("TEST_ONLY_NO_LIVE_KEY")
            shadow = client.post("/api/v1/recipes/import/text", json={"text": "鸡蛋2个，煎2分钟"})
            assert shadow.status_code == 202, shadow.text
            visible = _wait_job(client, shadow.json()["job_id"])
            assert visible["status"] == "completed"
            draft = visible["recipe"]
            assert client.post("/api/v1/recipes", json=draft).status_code == 201
            edited = {**draft, "name": "鸡蛋（已改）"}
            assert client.put("/api/v1/recipes/" + draft["recipe_id"], json=edited).status_code == 200
            correction = client.post(
                "/api/v1/recipes/" + draft["recipe_id"] + "/correction-candidates",
                json={"job_id": shadow.json()["job_id"],
                      "prior_recipe_sha256": recipe_digest(draft),
                      "changed_fields": ["name"]})
            assert correction.status_code == 202, correction.text
            assert correction.json()["review_status"] == "pending_human_review"
            assert correction.json()["training_eligible"] is False
            wrong_field = client.post(
                "/api/v1/recipes/" + draft["recipe_id"] + "/correction-candidates",
                json={"job_id": shadow.json()["job_id"],
                      "prior_recipe_sha256": recipe_digest(draft),
                      "changed_fields": ["tasks"]})
            assert wrong_field.status_code == 422
            second_edit = {**edited, "servings": edited["servings"] + 1}
            assert client.put("/api/v1/recipes/" + draft["recipe_id"],
                              json=second_edit).status_code == 200
            second_candidate = client.post(
                "/api/v1/recipes/" + draft["recipe_id"] + "/correction-candidates",
                json={"job_id": shadow.json()["job_id"],
                      "prior_recipe_sha256": recipe_digest(edited),
                      "changed_fields": ["tasks"]})
            assert second_candidate.status_code == 422
            valid_second = client.post(
                "/api/v1/recipes/" + draft["recipe_id"] + "/correction-candidates",
                json={"job_id": shadow.json()["job_id"],
                      "prior_recipe_sha256": recipe_digest(edited),
                      "changed_fields": ["servings"]})
            assert valid_second.status_code == 202, valid_second.text
            assert valid_second.json()["training_eligible"] is False
            for _ in range(100):
                if store.report()["shadow_terminal"] == 1:
                    break
                time.sleep(.01)
            assert store.report()["shadow_terminal"] == 1
            assert store.report()["correction_candidates"] == 2
            assert store.report()["correction_rate"] is None
            assert len(cloud_calls) == len(model_calls) == 1
            assert visible["recipe"]["recipe_id"] != "local-recipe"
            store.promote(canary_percent=10)
            canary = client.post("/api/v1/recipes/import/text", json={"text": "鸡蛋2个，煎2分钟"})
            assert canary.status_code == 202, canary.text
            served = _wait_job(client, canary.json()["job_id"])
            assert served["status"] == "completed", served
            assert served["recipe"]["recipe_id"] == "local-recipe"
            assert len(cloud_calls) == 1 and len(model_calls) == 2
            report = store.report()
            assert report["eligible"] == 2
            assert report["assigned_local"] == 1
            assert report["visible_terminal"] == 2
    finally:
        store.close()
        get_settings.cache_clear()


def test_simulated_rollout_rejects_configured_paid_cloud_key(tmp_path, monkeypatch):
    monkeypatch.setenv("COOK_ROLLOUT_DATABASE", str(tmp_path / "rollout.sqlite"))
    monkeypatch.setenv("COOK_DEEPSEEK_API_KEY", "TEST_ONLY_KEY")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="不能连接付费云端"):
            with TestClient(app):
                pass
    finally:
        get_settings.cache_clear()


def test_simulated_shadow_rejects_same_local_control(tmp_path, monkeypatch):
    monkeypatch.setenv("COOK_ROLLOUT_DATABASE", str(tmp_path / "rollout.sqlite"))
    monkeypatch.setenv("COOK_AI_PROVIDER", "local")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="对照必须"):
            with TestClient(app):
                pass
    finally:
        get_settings.cache_clear()


def test_simulated_shadow_rejects_unrelated_local_release(tmp_path, monkeypatch):
    path = tmp_path / "rollout.sqlite"
    store = RolloutStore(path)
    store.initialize(release_sha="a" * 64, prior_release_sha=None, phase="shadow")
    store.close()
    monkeypatch.setenv("COOK_ROLLOUT_DATABASE", str(path))
    monkeypatch.setenv("COOK_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/service.db")

    class OtherLocal:
        release = {"release_sha256": "b" * 64}

        async def close(self):
            return None

    async def fake_build_local(_settings):
        return OtherLocal()

    monkeypatch.setattr("service.lifecycle.build_local_provider", fake_build_local)
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="候选发布"):
            with TestClient(app):
                pass
    finally:
        get_settings.cache_clear()


def test_external_rollback_cancels_inflight_shadow_and_closes_inference(tmp_path):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    store.initialize(release_sha="a" * 64, prior_release_sha=None, phase="shadow")
    second = RolloutStore(tmp_path / "rollout.sqlite")
    assignment = store.assign(request_id="request1", principal_hash="b" * 64,
                              source_hash="c" * 64, mode="extract_text",
                              source_class="full_text")

    async def exercise():
        started = asyncio.Event()
        cancelled = asyncio.Event()

        class SlowLocal:
            async def complete(self, _request):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

        worker = ImportWorker(None, None)
        worker.local_provider = SlowLocal()
        worker.rollout_monitor = store
        task = asyncio.create_task(worker._shadow(
            "request1", {"source": "text", "text": "自编"}, assignment))
        await asyncio.wait_for(started.wait(), 1)
        receipt = second.rollback(receipt_id="rollback1", reason="manual")
        assert receipt["cancelled_shadow_requests"] == 1
        await asyncio.wait_for(task, 1)
        assert cancelled.is_set()
        assert store.report()["shadow_terminal"] == 1

    try:
        asyncio.run(exercise())
    finally:
        second.close()
        store.close()
