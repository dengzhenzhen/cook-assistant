"""Independent T21 API wiring checks with fake providers and no network transport."""

import asyncio
import hashlib
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from service import lifecycle
from service.app import app
from service.config import get_settings
from service.rollout_monitor import RolloutStore, recipe_digest
from service.schemas import Recipe


def _local_bucket():
    for index in range(1000):
        release = f"{index:064x}"
        principal = hashlib.sha256((release + "local-developer").encode()).hexdigest()
        if int(hashlib.sha256((release + principal).encode()).hexdigest(), 16) % 100 < 10:
            return release
    raise AssertionError("no self-authored canary bucket")


def _wait_job(client, job_id, *, headers=None):
    for _ in range(150):
        row = client.get("/api/v1/import-jobs/" + job_id, headers=headers).json()
        if row["status"] in {"completed", "failed"}:
            return row
        time.sleep(0.01)
    raise AssertionError("synthetic import did not terminate")


def _configure(tmp_path, monkeypatch, *, release=None):
    monkeypatch.setenv("COOK_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/service.db")
    monkeypatch.setenv("COOK_ALLOW_DEVELOPMENT_LOGIN", "true")
    monkeypatch.setenv("COOK_ROLLOUT_DATABASE", str(tmp_path / "rollout.sqlite"))
    monkeypatch.setenv("COOK_DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("COOK_AI_MINUTE_LIMIT", "10")
    get_settings.cache_clear()
    selected = release or _local_bucket()
    store = RolloutStore(tmp_path / "rollout.sqlite")
    store.initialize(release_sha=selected, prior_release_sha="f" * 64,
                     phase="shadow")
    store.configure_guard({"version": "t21-guard-1", "scope": "SIMULATED_FIXTURE",
        "target_profile_sha256": "e" * 64, "min_terminal": 1,
        "min_auto_pass_rate": 0, "max_fallback_rate": 1,
        "max_timeout_rate": 1, "max_p95_end_to_end_ms": 100000})
    store.close()
    return selected


class _FakeLocal:
    release = {"release_sha256": "synthetic-release", "route": "direct", "evidence": {
        "model_gguf": {"sha256": "synthetic-model"},
        "t13_index_manifest": {"sha256": "synthetic-index"}}}

    def __init__(self, *, slow=False):
        self.calls = 0
        self.slow = slow
        self.entered = threading.Event()
        self.cancelled = threading.Event()
        self.closed = False

    async def complete(self, _request):
        self.calls += 1
        self.entered.set()
        if self.slow:
            try:
                await asyncio.sleep(10)
            finally:
                self.cancelled.set()
        recipe = Recipe.model_validate({"recipe_id": "local-draft", "name": "自编菜",
            "confirmed": False, "source_type": "text", "tasks": [{"id": "cook",
                "recipe_id": "local-draft", "name": "炒菜", "duration_seconds": 60}]})
        return {"recipe": recipe, "result": {"contract_version": "1.0"},
                "used_sources": [], "usage": None}

    async def close(self):
        self.closed = True


def _mock_cloud(calls):
    async def complete(_settings, text, _images=None):
        calls.append(text)
        return json.dumps({"name": "自编菜", "servings": 1,
            "ingredients": [{"name": "鸡蛋", "quantity": "1", "unit": "个"}],
            "tasks": [{"id": "cook", "recipe_id": "control-draft", "name": "炒菜",
                       "duration_seconds": 60}]}), {"prompt_tokens": 1,
                                                 "completion_tokens": 1}
    return complete


def test_shadow_draft_stays_hidden_cache_is_idempotent_then_canary_is_local(
        tmp_path, monkeypatch):
    release = _configure(tmp_path, monkeypatch)
    local = _FakeLocal()
    local.release = {**local.release, "release_sha256": release}
    cloud_calls = []
    monkeypatch.setattr("service.lifecycle.build_local_provider", lambda _settings: _async(local))
    monkeypatch.setattr("service.imports.complete", _mock_cloud(cloud_calls))
    monitor = RolloutStore(tmp_path / "rollout.sqlite")
    try:
        with TestClient(app) as client:
            # The test-only transport is injected after startup. A configured real key is
            # rejected by lifecycle; no paid provider is reachable in this fixture.
            client.app.state.settings.deepseek_api_key = SecretStr("DUMMY_TEST_ONLY")
            payload = {"text": "鸡蛋1个炒制", "mode": "extract_text"}
            first = client.post("/api/v1/recipes/import/text", json=payload)
            assert first.status_code == 202
            first_id = first.json()["job_id"]
            visible = _wait_job(client, first_id)
            for _ in range(100):
                if monitor.report()["shadow_terminal"] == 1:
                    break
                time.sleep(0.01)
            assert visible["status"] == "completed"
            assert visible["recipe"]["recipe_id"] != "local-draft"
            assert visible["recipe"]["confirmed"] is False
            assert local.calls == len(cloud_calls) == 1
            same = client.post("/api/v1/recipes/import/text", json=payload)
            assert same.status_code == 202 and same.json()["job_id"] == first_id
            assert local.calls == len(cloud_calls) == 1
            assert monitor.report()["shadow_terminal"] == 1
            monitor.promote(canary_percent=10)
            second = client.post("/api/v1/recipes/import/text", json=payload)
            assert second.status_code == 202 and second.json()["job_id"] != first_id
            served = _wait_job(client, second.json()["job_id"])
            assert served["recipe"]["recipe_id"] == "local-draft"
            assert served["recipe"]["confirmed"] is False
            assert local.calls == 2 and len(cloud_calls) == 1
            report = monitor.report()
            assert report["eligible"] == 2 and report["assigned_local"] == 1
            assert report["visible_terminal"] == 2 and report["shadow_terminal"] == 1
            receipt = monitor.rollback(receipt_id="rollback1", reason="manual")
            assert receipt["next_route"] == "f" * 64
            stopped = client.post("/api/v1/recipes/import/text", json=payload)
            assert stopped.status_code == 503
            assert local.calls == 2 and len(cloud_calls) == 1
    finally:
        monitor.close()
        get_settings.cache_clear()


def test_shadow_control_arm_does_not_serve_the_same_local_model(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    monkeypatch.setenv("COOK_AI_PROVIDER", "local")
    get_settings.cache_clear()
    local = _FakeLocal()
    constructed = []

    async def build(_settings):
        constructed.append(True)
        return local

    monkeypatch.setattr("service.lifecycle.build_local_provider", build)
    try:
        with pytest.raises(RuntimeError, match="对照必须"):
            with TestClient(app):
                pytest.fail("local candidate was started as its own shadow control")
        assert constructed == [] and local.calls == 0
    finally:
        get_settings.cache_clear()


async def _async(value):
    return value


def test_rollout_release_mismatch_fails_startup_and_closes_candidate(tmp_path, monkeypatch):
    selected = _configure(tmp_path, monkeypatch)
    local = _FakeLocal()
    assert local.release["release_sha256"] != selected
    monkeypatch.setattr("service.lifecycle.build_local_provider", lambda _settings: _async(local))
    try:
        with pytest.raises(RuntimeError, match="候选发布"):
            with TestClient(app):
                pytest.fail("mismatched local release reached service startup")
        assert local.closed and local.calls == 0
    finally:
        get_settings.cache_clear()


def test_lifespan_binds_release_sha_before_worker_without_testclient(tmp_path, monkeypatch):
    """Exercise the real startup branch without FastAPI sockets or application DB."""
    release = _configure(tmp_path, monkeypatch)

    class FakeEngine:
        def __init__(self):
            self.disposed = False

        def begin(self):
            engine = self

            class Begin:
                async def __aenter__(self):
                    return engine

                async def __aexit__(self, *_args):
                    pass

            return Begin()

        async def run_sync(self, _function):
            pass

        async def dispose(self):
            self.disposed = True

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def get(self, *_args):
            return object()

        async def scalar(self, *_args):
            return object()

        async def commit(self):
            pass

    class FakeWorker:
        def __init__(self, _sessions, _settings):
            self.local_provider = None
            self.rollout_monitor = None
            self.shadow_tasks = set()
            self.restored = False

        async def restore(self):
            self.restored = True

        async def run(self):
            await asyncio.Event().wait()

    settings = SimpleNamespace(local_max_queue=8, development_mode=True,
        rollout_database=tmp_path / "rollout.sqlite", deepseek_api_key=SecretStr(""),
        ai_provider="deepseek", database_url="mock://not-opened", local_max_concurrency=1)
    monkeypatch.setattr(lifecycle, "get_settings", lambda: settings)
    monkeypatch.setattr(lifecycle, "async_sessionmaker", lambda *_args, **_kwargs: FakeSession)
    monkeypatch.setattr(lifecycle, "ImportWorker", FakeWorker)
    engines = []
    locals_built = []

    def make_engine(_url):
        engine = FakeEngine()
        engines.append(engine)
        return engine

    async def build_local(_settings):
        provider = _FakeLocal()
        provider.release = {**provider.release,
                            "release_sha256": release if len(locals_built) else "e" * 64}
        locals_built.append(provider)
        return provider

    monkeypatch.setattr(lifecycle, "make_engine", make_engine)
    monkeypatch.setattr(lifecycle, "build_local_provider", build_local)

    async def exercise():
        synthetic_app = SimpleNamespace(state=SimpleNamespace())
        with pytest.raises(RuntimeError, match="候选发布"):
            async with lifecycle.lifespan(synthetic_app):
                pytest.fail("mismatched release entered service")
        assert engines[0].disposed and locals_built[0].closed
        assert not hasattr(synthetic_app.state, "import_worker")
        aligned_app = SimpleNamespace(state=SimpleNamespace())
        async with lifecycle.lifespan(aligned_app):
            assert aligned_app.state.import_worker.restored
            assert aligned_app.state.local_provider.release["release_sha256"] == release
        assert engines[1].disposed and locals_built[1].closed

    asyncio.run(exercise())


def _saved_control_correction_fixture(client, *, headers=None):
    imported = client.post("/api/v1/recipes/import/text", json={"text": "鸡蛋1个炒制"},
                           headers=headers)
    assert imported.status_code == 202
    job_id = imported.json()["job_id"]
    draft = _wait_job(client, job_id, headers=headers)["recipe"]
    assert draft is not None and draft["confirmed"] is False
    assert client.post("/api/v1/recipes", json=draft, headers=headers).status_code == 201
    revised = {**draft, "name": "自编菜（已改）"}
    saved = client.put("/api/v1/recipes/" + draft["recipe_id"], json=revised,
                       headers=headers)
    assert saved.status_code == 200
    return job_id, draft, saved.json()


def test_correction_api_binds_owner_job_saved_recipe_and_pending_status(tmp_path, monkeypatch):
    release = _configure(tmp_path, monkeypatch)
    monkeypatch.setenv("COOK_ALLOW_DEVELOPMENT_LOGIN", "false")
    monkeypatch.setenv("COOK_JWT_SECRET", "self-authored-test-secret-0123456789012345")
    get_settings.cache_clear()
    local = _FakeLocal()
    local.release = {**local.release, "release_sha256": release}
    monkeypatch.setattr("service.lifecycle.build_local_provider", lambda _settings: _async(local))
    monkeypatch.setattr("service.imports.complete", _mock_cloud([]))
    try:
        with TestClient(app) as client:
            client.app.state.settings.deepseek_api_key = SecretStr("DUMMY_TEST_ONLY")
            registered_first = client.post("/api/v1/auth/register", json={
                "email": "first@example.test", "password": "Test-only-password-123"})
            assert registered_first.status_code == 201, registered_first.text
            first_headers = {"Authorization": "Bearer " +
                             registered_first.json()["access_token"]}
            job_id, draft, _saved = _saved_control_correction_fixture(
                client, headers=first_headers)
            path = "/api/v1/recipes/" + draft["recipe_id"] + "/correction-candidates"
            payload = {"job_id": job_id, "prior_recipe_sha256": recipe_digest(draft),
                       "changed_fields": ["name"]}
            first = client.post(path, json=payload, headers=first_headers)
            assert first.status_code == 202, first.text
            assert first.json()["review_status"] == "pending_human_review"
            assert first.json()["training_eligible"] is False
            assert client.post(path, json=payload, headers=first_headers).json() == first.json()
            registered = client.post("/api/v1/auth/register", json={
                "email": "second@example.test", "password": "Test-only-password-123"})
            assert registered.status_code == 201, registered.text
            second_headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
            assert client.post(path, json=payload, headers=second_headers).status_code == 404
            assert client.post(path, json={**payload, "job_id": "wrong-job"},
                               headers=first_headers).status_code == 404
            assert client.post(path, json={**payload,
                "prior_recipe_sha256": "0" * 64}, headers=first_headers).status_code == 422
            monitor = RolloutStore(tmp_path / "rollout.sqlite")
            try:
                report = monitor.report()
                assert report["correction_candidates"] == 1
                assert report["correction_rate"] is None
                assert report["user_decision_denominator"] is None
                raw = "\n".join(monitor.db.iterdump())
                assert "自编菜（已改）" not in raw
                assert "鸡蛋1个炒制" not in raw
                row = monitor.db.execute("SELECT review_status,training_eligible FROM "
                                         "correction_candidates").fetchone()
                assert tuple(row) == ("pending_human_review", 0)
            finally:
                monitor.close()
    finally:
        get_settings.cache_clear()


def test_second_correction_rejects_false_changed_field_label(tmp_path, monkeypatch):
    release = _configure(tmp_path, monkeypatch)
    local = _FakeLocal()
    local.release = {**local.release, "release_sha256": release}
    monkeypatch.setattr("service.lifecycle.build_local_provider", lambda _settings: _async(local))
    monkeypatch.setattr("service.imports.complete", _mock_cloud([]))
    try:
        with TestClient(app) as client:
            client.app.state.settings.deepseek_api_key = SecretStr("DUMMY_TEST_ONLY")
            job_id, draft, first_saved = _saved_control_correction_fixture(client)
            path = "/api/v1/recipes/" + draft["recipe_id"] + "/correction-candidates"
            first = client.post(path, json={"job_id": job_id,
                "prior_recipe_sha256": recipe_digest(draft), "changed_fields": ["name"]})
            assert first.status_code == 202
            second_saved = client.put("/api/v1/recipes/" + draft["recipe_id"],
                                      json={**first_saved, "servings": 2})
            assert second_saved.status_code == 200
            # Actual second change is servings; the submitted tasks label is false.
            false_label = client.post(path, json={"job_id": job_id,
                "prior_recipe_sha256": recipe_digest(first_saved),
                "changed_fields": ["tasks"]})
            assert false_label.status_code == 422
            actual_label = client.post(path, json={"job_id": job_id,
                "prior_recipe_sha256": recipe_digest(first_saved),
                "changed_fields": ["servings"]})
            assert actual_label.status_code == 202, actual_label.text
            assert actual_label.json()["training_eligible"] is False
            monitor = RolloutStore(tmp_path / "rollout.sqlite")
            try:
                assert monitor.report()["correction_candidates"] == 2
                rows = monitor.db.execute("SELECT field_digests_json FROM correction_candidates "
                                          "ORDER BY rowid").fetchall()
                assert all(row[0] is not None for row in rows)
                assert "自编菜（已改）" not in "\n".join(monitor.db.iterdump())
            finally:
                monitor.close()
    finally:
        get_settings.cache_clear()


def test_rollback_cancels_inflight_shadow_before_reporting_stopped(tmp_path, monkeypatch):
    release = _configure(tmp_path, monkeypatch)
    local = _FakeLocal(slow=True)
    local.release = {**local.release, "release_sha256": release}
    cloud_calls = []
    monkeypatch.setattr("service.lifecycle.build_local_provider", lambda _settings: _async(local))
    monkeypatch.setattr("service.imports.complete", _mock_cloud(cloud_calls))
    monitor = RolloutStore(tmp_path / "rollout.sqlite")
    try:
        with TestClient(app) as client:
            client.app.state.settings.deepseek_api_key = SecretStr("DUMMY_TEST_ONLY")
            response = client.post("/api/v1/recipes/import/text", json={"text": "鸡蛋1个炒制"})
            assert response.status_code == 202
            assert _wait_job(client, response.json()["job_id"])["status"] == "completed"
            assert local.entered.wait(timeout=1)
            cli = Path(__file__).resolve().parents[2] / "backend/scripts/rollout_monitor.py"
            rollback = subprocess.run([sys.executable, str(cli), "--database",
                str(tmp_path / "rollout.sqlite"), "rollback", "--receipt-id", "rollback1",
                "--reason", "model_load_failure"], capture_output=True, text=True,
                check=False)
            assert rollback.returncode == 0, rollback.stderr
            receipt = json.loads(rollback.stdout)
            assert receipt["next_route"] == "f" * 64
            assert receipt["cancelled_shadow_requests"] == 1
            assert local.cancelled.wait(timeout=1)
            for _ in range(100):
                if not client.app.state.import_worker.shadow_tasks:
                    break
                time.sleep(0.01)
            assert not client.app.state.import_worker.shadow_tasks
            assert monitor.report()["shadow_terminal"] == 1
            assert monitor.db.execute("SELECT COUNT(*) FROM rollout_events WHERE arm='shadow_local'").fetchone()[0] == 1
    finally:
        monitor.close()
        get_settings.cache_clear()
