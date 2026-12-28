import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import (
    CallBudget,
    Collector,
    DeepSeekClient,
    DomainGate,
    RequestFailure,
    full_recipe_text,
    import_manifest,
    safe_source_url,
)
from recipe_distillation.data_store import DataStore

BODY = "食材：鸡蛋2个，番茄2个。\n步骤：先切番茄，然后打散鸡蛋，锅中放入鸡蛋翻炒，加入番茄继续翻炒，煮到软烂后装盘。出锅前再加入少量盐，轻轻搅拌后装盘。盛到盘中以后趁热食用，保留原来的汤汁。"
BODY2 = "食材：土豆2个，青椒1个。\n步骤：先切土豆丝，再切青椒，放入锅中翻炒，加入少量水煮一会儿，翻炒后装盘。再次加入青椒翻炒至断生，撒盐后盛出。最后检查土豆丝是否熟透，装盘即可食用。"


def store(tmp_path):
    return DataStore(tmp_path / "sources.sqlite")


def test_search_full_content_fetches_only_snippet_and_cache_short_circuits(tmp_path):
    requests = []

    def handler(request):
        requests.append((request.url.path, request.content))
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [
                {"url": "https://example.org/a", "content": BODY},
                {"url": "https://example.net/b", "snippet": "brief"},
            ]})
        return httpx.Response(200, json={"url": "https://example.net/b", "content": BODY2})

    db = store(tmp_path)
    client = DeepSeekClient("fake", httpx.MockTransport(handler), gate=DomainGate(interval_seconds=0))
    budget = CallBudget(3, 0.003, simulated=True)
    collector = Collector(db, client, budget, "test license")
    try:
        first = collector.collect("seed-1", "番茄炒蛋")
        assert first["status"] == "succeeded" and first["mode"] == "SIMULATED"
        assert len(requests) == 2
        assert db.connection.execute("SELECT count(*) FROM sources").fetchone()[0] == 0
        second = collector.collect("seed-1", "番茄炒蛋")
        assert second["cache_hit"] is True and len(requests) == 2
        assert db.connection.execute("SELECT count(*) FROM collection_attempts").fetchone()[0] == 2
    finally:
        client.close()
        db.close()


@pytest.mark.parametrize("url", [
    "file:///tmp/a", "http://127.0.0.1/a", "https://[::1]/", "http://localhost/a",
    "https://user:pass@example.org/a", "https://example.org:8080/a",
    "https://example.org/a?api_key=x", "https://example.org:bad/a",
    "http://0177.0.0.1/a", "http://0x7f.0.0.1/a", "http://127.1/a",
])
def test_unsafe_urls_rejected(url):
    with pytest.raises(ValueError):
        safe_source_url(url)


def test_429_retries_then_success_and_404_terminates(tmp_path):
    codes = iter((429, 200))

    def handler(request):
        code = next(codes)
        return httpx.Response(code, json={"results": []} if code == 200 else {})

    db = store(tmp_path)
    client = DeepSeekClient("fake", httpx.MockTransport(handler), backoff_seconds=0,
                            gate=DomainGate(interval_seconds=0))
    try:
        result = Collector(db, client, CallBudget(3, 0.003, simulated=True), "license").collect(
            "seed-2", "菜"
        )
        assert result["status"] == "insufficient"
        assert [r[0] for r in db.connection.execute(
            "SELECT status_code FROM collection_attempts ORDER BY id"
        )] == [429, 200]
    finally:
        client.close()
        db.close()

    db = store(tmp_path)
    client = DeepSeekClient("fake", httpx.MockTransport(lambda _: httpx.Response(404)),
                            gate=DomainGate(interval_seconds=0))
    try:
        result = Collector(db, client, CallBudget(3, 0.003, simulated=True), "license").collect(
            "seed-3", "菜"
        )
        assert result["status"] == "failed" and result["error"] == "http_404"
        assert db.connection.execute(
            "SELECT count(*) FROM collection_attempts WHERE seed_id='seed-3'"
        ).fetchone()[0] == 1
    finally:
        client.close()
        db.close()


def test_timeout_is_retryable_and_redirected_fetch_is_rejected(tmp_path):
    db = store(tmp_path)

    def timeout(_request):
        raise httpx.ReadTimeout("timed out")

    client = DeepSeekClient("fake", httpx.MockTransport(timeout), max_attempts=2,
                            backoff_seconds=0, gate=DomainGate(interval_seconds=0))
    try:
        result = Collector(db, client, CallBudget(2, 0.002, simulated=True), "license").collect(
            "timeout-seed", "菜"
        )
        assert result["status"] == "retryable"
        assert db.connection.execute(
            "SELECT count(*) FROM collection_attempts WHERE error_code='timeout'"
        ).fetchone()[0] == 2
    finally:
        client.close()

    def redirected(request):
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [
                {"url": "https://example.org/a", "snippet": "short"},
            ]})
        return httpx.Response(200, json={"url": "http://127.0.0.1/secret", "content": BODY})

    client = DeepSeekClient("fake", httpx.MockTransport(redirected),
                            gate=DomainGate(interval_seconds=0))
    try:
        result = Collector(db, client, CallBudget(2, 0.002, simulated=True), "license").collect(
            "redirect-seed", "菜"
        )
        assert result["status"] == "insufficient" and result["source_count"] == 0
        assert db.connection.execute(
            "SELECT detail FROM collection_outcomes WHERE seed_id='redirect-seed'"
        ).fetchone()[0] == "private source IP is forbidden"
    finally:
        client.close()
        db.close()


def test_empty_fetch_body_is_terminal_for_candidate(tmp_path):
    def handler(request):
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [
                {"url": "https://example.org/a", "summary": BODY},
            ]})
        return httpx.Response(200, json={"content": ""})

    db = store(tmp_path)
    client = DeepSeekClient("fake", httpx.MockTransport(handler),
                            gate=DomainGate(interval_seconds=0))
    try:
        result = Collector(db, client, CallBudget(2, 0.002, simulated=True), "license").collect(
            "empty-seed", "菜"
        )
        assert result["status"] == "insufficient" and result["source_count"] == 0
        assert db.connection.execute(
            "SELECT detail FROM collection_outcomes WHERE seed_id='empty-seed'"
        ).fetchone()[0] == "empty_body"
    finally:
        client.close()
        db.close()


def test_import_manifest_provenance_and_idempotence(tmp_path):
    db = store(tmp_path)
    manifest = tmp_path / "manifest.jsonl"
    row = {"url": "https://example.org/a", "fetched_at": datetime.now(timezone.utc).isoformat(),
           "content_hash": hashlib.sha256(BODY.encode()).hexdigest(),
           "license_basis": "public test license", "raw_text": BODY,
           "source_id": "original-1", "family_id": "family-1"}
    manifest.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        assert import_manifest(db, manifest)["imported"] == 1
        assert import_manifest(db, manifest)["imported"] == 0
        saved = db.connection.execute("SELECT * FROM sources").fetchone()
        assert saved["url"] == row["url"] and saved["content_hash"] == row["content_hash"]
        assert saved["source_id"] == "original-1" and saved["family_id"] == "family-1"
        assert db.connection.execute("SELECT DISTINCT mode FROM collection_outcomes").fetchone()[0] == "IMPORT"
    finally:
        db.close()


def test_import_reports_bad_timestamp_without_aborting_other_rows(tmp_path):
    db = store(tmp_path)
    path = tmp_path / "manifest.jsonl"
    valid = {"url": "https://example.org/a", "fetched_at": "2026-11-18T06:00:00Z",
             "content_hash": hashlib.sha256(BODY.encode()).hexdigest(),
             "license_basis": "public test license", "raw_text": BODY}
    invalid = {**valid, "url": "https://example.net/b", "fetched_at": 123}
    path.write_text("\n".join(json.dumps(row) for row in (invalid, valid)) + "\n")
    try:
        result = import_manifest(db, path)
        assert result["imported"] == 1 and result["errors"][0]["line"] == 1
    finally:
        db.close()


def test_paid_calls_require_both_switch_and_budget():
    with pytest.raises(ValueError):
        CallBudget(1, 0.01)
    with pytest.raises(ValueError):
        CallBudget(0, 0.01, allow_paid=True)
    with pytest.raises(ValueError):
        CallBudget(1, 0, allow_paid=True)


@pytest.mark.parametrize("calls,cost,price", [
    (float("nan"), 1, 0.00075), (float("inf"), 1, 0.00075),
    (True, 1, 0.00075), (1, float("nan"), 0.00075),
    (1, float("inf"), 0.00075), (1, True, 0.00075),
    (1, 1, float("nan")), (1, 1, float("inf")), (1, 1, True),
])
def test_budget_rejects_nonfinite_and_boolean_inputs(calls, cost, price):
    with pytest.raises(ValueError, match="invalid call budget"):
        CallBudget(calls, cost, simulated=True, price_per_call_usd=price)


def test_budget_revalidates_mutated_limits_before_every_reservation():
    budget = CallBudget(3, 1, simulated=True)
    for name, value in (("max_calls", float("nan")), ("max_cost_usd", float("inf")),
                        ("price_per_call_usd", True), ("simulated", 1)):
        original = getattr(budget, name)
        setattr(budget, name, value)
        with pytest.raises(ValueError, match="invalid call budget"):
            budget.reserve()
        assert budget.calls == 0
        setattr(budget, name, original)


def test_budget_does_not_allow_fractional_overrun():
    budget = CallBudget(1, 0.00075 - 5e-13, simulated=True)
    with pytest.raises(RequestFailure, match="budget_exhausted"):
        budget.reserve()
    assert budget.calls == 0
    exact = CallBudget(1, 0.00075, simulated=True)
    exact.reserve()
    assert exact.calls == 1


def test_live_collection_rejects_underpriced_per_call_reservation():
    client = DeepSeekClient("in-memory-test-placeholder", gate=DomainGate(interval_seconds=0))
    budget = CallBudget(1, 1, allow_paid=True, price_per_call_usd=0)
    try:
        with pytest.raises(ValueError, match="Search/Fetch call price"):
            client.request("search", {"query": "菜"}, budget, time.monotonic() + 1)
        assert budget.calls == 0
    finally:
        client.close()


def test_library_rejects_simulated_budget_for_live_client(tmp_path):
    db = store(tmp_path)
    client = DeepSeekClient("fake", gate=DomainGate(interval_seconds=0))
    simulated_budget = CallBudget(2, 0.002, simulated=True)
    try:
        with pytest.raises(ValueError, match="modes differ"):
            Collector(db, client, simulated_budget, "license")
        with pytest.raises(ValueError, match="modes differ"):
            client.request("search", {"query": "菜"}, simulated_budget, time.monotonic() + 1)
        assert simulated_budget.calls == 0
    finally:
        client.close()
        db.close()


def test_incomplete_seed_reuses_search_cache_without_new_calls(tmp_path):
    requests = []

    def handler(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"results": [
            {"url": "https://example.org/a", "content": BODY},
        ]})

    db = store(tmp_path)
    client = DeepSeekClient("fake", httpx.MockTransport(handler),
                            gate=DomainGate(interval_seconds=0))
    budget = CallBudget(2, 0.002, simulated=True)
    collector = Collector(db, client, budget, "license")
    try:
        first = collector.collect("one-source", "菜")
        second = collector.collect("one-source", "菜")
        assert first["status"] == second["status"] == "insufficient"
        assert requests == ["/v1/tools/search"]
        assert db.connection.execute(
            "SELECT count(*) FROM collection_attempts WHERE seed_id='one-source'"
        ).fetchone()[0] == 1
        assert budget.calls == 1
    finally:
        client.close()
        db.close()


def test_cli_requires_environment_key_after_paid_budget_gate(tmp_path):
    root = Path(__file__).resolve().parents[2]
    script = root / "finetuning/scripts/collect_sources.py"
    base = [sys.executable, str(script), "--database", str(tmp_path / "none.sqlite"),
            "deepseek", "--seed-id", "seed", "--dish-name", "菜",
            "--license-basis", "public license"]
    env = os.environ.copy()
    env.pop("COOK_DEEPSEEK_API_KEY", None)
    env["PYTHONPATH"] = f"{root / 'backend'}:{root / 'finetuning/src'}"
    missing_budget = subprocess.run(base, env=env, text=True, capture_output=True,
                                    check=False)
    assert missing_budget.returncode == 2
    assert "positive call and USD limits" in missing_budget.stderr
    missing_key = subprocess.run(base + ["--allow-paid", "--max-calls", "1",
                                         "--max-cost-usd", "0.001"], env=env, text=True,
                                 capture_output=True, check=False)
    assert missing_key.returncode == 2
    assert "COOK_DEEPSEEK_API_KEY" in missing_key.stderr
    assert not (tmp_path / "none.sqlite").exists()


def test_numbered_markdown_operations_count_as_full_body():
    markdown = (
        "# 家常汤\n\n## 必备原料和工具\n- 鸡蛋\n- 清水\n\n"
        "## 操作\n1. 鸡蛋在碗中打散，再倒入香油。\n"
        "2. 水烧开后快速倒入碗中。\n3. 放入少量盐。\n"
        "这份做法记录了完整的食材清单和操作顺序，可根据人数调整份量。\n"
    )
    assert full_recipe_text(markdown) == markdown
