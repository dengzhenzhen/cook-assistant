"""Independent T05 boundaries for repeat spend and live authorization."""

import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import CallBudget, Collector, DeepSeekClient, DomainGate
from recipe_distillation.data_store import DataStore

BODY = (
    "食材：鸡蛋2个，番茄2个。\n步骤：先切番茄，然后打散鸡蛋，锅中放入鸡蛋翻炒，"
    "加入番茄继续翻炒，煮到软烂后装盘。出锅前再加入少量盐，轻轻搅拌后装盘。"
    "盛到盘中以后趁热食用，保留原来的汤汁。"
)


def test_partial_source_rerun_reuses_paid_search_response(tmp_path: Path):
    requests = []

    def handler(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"results": [
            {"url": "https://example.org/one", "content": BODY},
        ]})

    path = tmp_path / "sources.sqlite"
    store = DataStore(path)
    client = DeepSeekClient("fake", httpx.MockTransport(handler),
                            gate=DomainGate(interval_seconds=0))
    try:
        collector = Collector(store, client, CallBudget(2, 0.0015, simulated=True), "test license")
        first = collector.collect("seed-one", "番茄炒蛋", desired=2)
    finally:
        client.close()
        store.close()
    store = DataStore(path)
    client = DeepSeekClient("fake", httpx.MockTransport(handler),
                            gate=DomainGate(interval_seconds=0))
    try:
        second = Collector(store, client, CallBudget(2, 0.0015, simulated=True),
                           "test license").collect("seed-one", "番茄炒蛋", desired=2)
        assert first["status"] == second["status"] == "insufficient"
        assert first["source_ids"] == second["source_ids"]
        assert requests == ["/v1/tools/search"]
        assert store.connection.execute("SELECT count(*) FROM collection_search_cache").fetchone()[0] == 1
        assert store.connection.execute("SELECT count(*) FROM collection_attempts").fetchone()[0] == 1
    finally:
        client.close()
        store.close()


def test_live_client_rejects_simulated_budget_before_collection(tmp_path: Path):
    store = DataStore(tmp_path / "sources.sqlite")
    client = DeepSeekClient("fake")  # Construction performs no HTTP request.
    try:
        with pytest.raises(ValueError, match="modes differ"):
            Collector(store, client, CallBudget(1, 0.001, simulated=True), "test license")
    finally:
        client.close()
        store.close()


def test_empty_successful_search_is_persisted_without_second_attempt(tmp_path: Path):
    requests = []

    def handler(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"results": []})

    path = tmp_path / "sources.sqlite"
    for _ in range(2):
        store = DataStore(path)
        client = DeepSeekClient("fake", httpx.MockTransport(handler),
                                gate=DomainGate(interval_seconds=0))
        try:
            result = Collector(store, client, CallBudget(1, 0.00075, simulated=True),
                               "test license").collect("empty-seed", "菜")
            assert result["status"] == "insufficient" and result["source_count"] == 0
        finally:
            client.close()
            store.close()
    assert requests == ["/v1/tools/search"]


def test_retry_cannot_exceed_single_reserved_call(tmp_path: Path):
    requests = []

    def handler(request):
        requests.append(request.url.path)
        return httpx.Response(429)

    store = DataStore(tmp_path / "sources.sqlite")
    client = DeepSeekClient("fake", httpx.MockTransport(handler), max_attempts=3,
                            backoff_seconds=0, gate=DomainGate(interval_seconds=0))
    try:
        result = Collector(store, client, CallBudget(1, 0.00075, simulated=True),
                           "test license").collect("retry-seed", "菜")
        assert result["error"] == "budget_exhausted"
        assert requests == ["/v1/tools/search"]
        assert store.connection.execute("SELECT count(*) FROM collection_attempts").fetchone()[0] == 1
    finally:
        client.close()
        store.close()


def test_fetched_body_and_search_are_cached_after_partial_live_mode_run(tmp_path: Path):
    """A local-only transport exercises the DEEPSEEK persistence path without network I/O."""
    requests = []

    def handler(request):
        requests.append(request.url.path)
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [
                {"url": "https://example.org/one", "snippet": "short"},
            ]})
        return httpx.Response(200, json={"url": "https://example.org/one", "content": BODY})

    class LocalTransport(httpx.BaseTransport):
        def __init__(self):
            self.mock = httpx.MockTransport(handler)

        def handle_request(self, request):
            return self.mock.handle_request(request)

        def close(self):
            self.mock.close()

    path = tmp_path / "sources.sqlite"
    for _ in range(2):
        store = DataStore(path)
        client = DeepSeekClient("fake", LocalTransport(), gate=DomainGate(interval_seconds=0))
        try:
            result = Collector(store, client, CallBudget(2, 0.0015, allow_paid=True),
                               "test license").collect("partial-seed", "菜")
            assert result["status"] == "insufficient" and result["source_count"] == 1
            assert store.connection.execute("SELECT count(*) FROM sources").fetchone()[0] == 1
            assert store.connection.execute("SELECT count(*) FROM collection_attempts").fetchone()[0] == 2
            assert store.connection.execute(
                "SELECT count(*) FROM collection_attempts WHERE actual_cost_usd IS NOT NULL"
            ).fetchone()[0] == 0
        finally:
            client.close()
            store.close()
    assert requests == ["/v1/tools/search", "/v1/tools/fetch"]


def test_cli_reads_only_environment_key_after_budget_gate(tmp_path: Path):
    root = Path(__file__).parents[3]
    script = root / "finetuning/scripts/collect_sources.py"
    database = tmp_path / "none.sqlite"
    base = [sys.executable, str(script), "--database", str(database), "deepseek",
            "--seed-id", "seed", "--dish-name", "菜", "--license-basis", "public license"]
    env = os.environ.copy()
    env["PYTHONPATH"] = f"{root / 'backend'}:{root / 'finetuning/src'}"
    env["COOK_DEEPSEEK_API_KEY"] = "QA_FAKE_SECRET_SENTINEL"
    zero = subprocess.run(base, env=env, capture_output=True, text=True, check=False)
    assert zero.returncode == 2
    assert "positive call and USD limits" in zero.stderr
    assert "QA_FAKE_SECRET_SENTINEL" not in zero.stderr + zero.stdout
    env.pop("COOK_DEEPSEEK_API_KEY")
    missing = subprocess.run(base + ["--allow-paid", "--max-calls", "1",
                                     "--max-cost-usd", "0.001"], env=env,
                             capture_output=True, text=True, check=False)
    assert missing.returncode == 2
    assert "COOK_DEEPSEEK_API_KEY environment variable is required" in missing.stderr
    assert "QA_FAKE_SECRET_SENTINEL" not in missing.stderr + missing.stdout
    file_arg = subprocess.run(base + ["--api-key-file", str(tmp_path / "secret.txt")],
                              env=env, capture_output=True, text=True, check=False)
    assert file_arg.returncode == 2 and "unrecognized arguments" in file_arg.stderr
    assert not database.exists()
