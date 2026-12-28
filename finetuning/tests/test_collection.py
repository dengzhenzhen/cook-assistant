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

from recipe_distillation import collection
from recipe_distillation.collection import (
    PROSE_IMPORT_PIPELINE,
    CallBudget,
    Collector,
    DeepSeekClient,
    DomainGate,
    RequestFailure,
    full_recipe_text,
    import_manifest,
    publisher_identity,
    safe_source_url,
)
from recipe_distillation.data_store import DataStore, SourceInput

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
        assert all(row["basis"] == "host_only_unverified" for row in first["publisher_groups"])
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


@pytest.fixture
def annotated_prose():
    raw = ("===荷葉米糕===\n\n　　取精白糯米，以清泉浸一時。將香蕈細切，拌以麻油，置米於甑。"
           "取荷葉覆之，以旺火蒸熟。取出略候片刻，再撒切碎之香蕈，仍覆荷葉，食時去葉。"
           "亦可於上桌時配以淡醬，味香。\n\n")

    def spans(quotes):
        return [{"start": raw.index(quote, raw.index("\n")), "text": quote} for quote in quotes]

    return {
        "url": "https://zh.wikisource.org/w/index.php?oldid=345678#荷葉米糕",
        "fetched_at": "2026-12-01T12:01:02Z",
        "content_hash": hashlib.sha256(raw.encode()).hexdigest(),
        "license_basis": "Public domain example",
        "raw_text": raw,
        "source_id": "classical-recipe-345678",
        "training_eligible": False,
        "prose_evidence": {
            "ingredients": spans(["糯米", "香蕈", "麻油", "荷葉"]),
            "steps": spans(["以清泉浸一時", "將香蕈細切", "拌以麻油", "以旺火蒸熟"]),
        },
    }


def test_prose_import_preserves_fragments_and_ties_receipts_to_evidence(tmp_path, annotated_prose):
    manifest = tmp_path / "prose.jsonl"
    manifest.write_text(json.dumps(annotated_prose, ensure_ascii=False) + "\n", encoding="utf-8")
    db = store(tmp_path)
    try:
        ordinary = import_manifest(db, manifest)
        assert ordinary["imported"] == 0
        assert ordinary["errors"] == [{"line": 1, "error": "missing_ingredients_section"}]
        recorded = import_manifest(db, manifest, prose=True)
        assert recorded == {"mode": "IMPORT_PROSE", "imported": 1, "errors": [], "deepseek_calls": 0,
                            "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}
        assert import_manifest(db, manifest, prose=True)["imported"] == 0
        with pytest.raises(ValueError, match="different database"):
            import_manifest(db, manifest)
        source = db.connection.execute("SELECT * FROM sources").fetchone()
        for name in ("raw_text", "content_hash", "url"):
            assert source[name] == annotated_prose[name]
        assert db.connection.execute("SELECT pipeline_version FROM tasks").fetchone()[0] == PROSE_IMPORT_PIPELINE
        assert db.connection.execute("SELECT DISTINCT detail FROM collection_outcomes").fetchone()[0] == (
            recorded["manifest_sha256"])
        assert db.connection.execute("SELECT count(*) FROM collection_attempts").fetchone()[0] == 0
    finally:
        db.close()


@pytest.mark.parametrize("malformation", ["hash", "eligible", "host", "anchor", "offset", "order", "action"])
def test_prose_import_rejects_invalid_sources_and_spans(tmp_path, annotated_prose, malformation):
    row = annotated_prose
    steps = row["prose_evidence"]["steps"]
    if malformation == "hash":
        row["content_hash"] = "0" * 64
    elif malformation == "eligible":
        row["training_eligible"] = True
    elif malformation == "host":
        row["url"] = row["url"].replace("zh.wikisource.org", "example.com")
    elif malformation == "anchor":
        row["url"] = row["url"].replace("#荷葉米糕", "#別的章節")
    elif malformation == "offset":
        steps[0]["start"] = True
    elif malformation == "order":
        steps[0], steps[1] = steps[1], steps[0]
    elif malformation == "action":
        quote = "味香"
        steps[-1] = {"start": row["raw_text"].index(quote), "text": quote}
    manifest = tmp_path / "prose.jsonl"
    manifest.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
    db = store(tmp_path)
    try:
        result = import_manifest(db, manifest, prose=True)
        assert result["imported"] == 0
        assert result["errors"][0]["line"] == 1
        assert db.connection.execute("SELECT count(*) FROM sources").fetchone()[0] == 0
    finally:
        db.close()


def test_prose_import_rolls_back_if_task_creation_is_interrupted(tmp_path, annotated_prose, monkeypatch):
    manifest = tmp_path / "prose.jsonl"
    manifest.write_text(json.dumps(annotated_prose), encoding="utf-8")

    def interrupt(*args):
        raise RuntimeError("interrupted")

    db = store(tmp_path)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(db, "create_task", interrupt)
            with pytest.raises(RuntimeError, match="interrupted"):
                import_manifest(db, manifest, prose=True)
        for table in ("sources", "tasks", "collection_outcomes"):
            assert db.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    finally:
        db.close()

    reopened = store(tmp_path)
    try:
        assert import_manifest(reopened, manifest, prose=True)["imported"] == 1
    finally:
        reopened.close()


def test_prose_rechecks_database_after_concurrent_regular_import(tmp_path, annotated_prose, monkeypatch):
    prose = tmp_path / "prose.jsonl"
    prose.write_text(json.dumps(annotated_prose), encoding="utf-8")
    regular = tmp_path / "regular.jsonl"
    regular.write_text(json.dumps({
        **annotated_prose, "url": "https://example.org/recipe", "source_id": "regular-source",
        "raw_text": BODY, "content_hash": hashlib.sha256(BODY.encode()).hexdigest(),
    }), encoding="utf-8")
    validate = collection._prose_recipe_text
    candidate_store, regular_store = store(tmp_path), store(tmp_path)

    def import_regular_before_prose_write(*args):
        assert import_manifest(regular_store, regular)["imported"] == 1
        return validate(*args)

    try:
        monkeypatch.setattr(collection, "_prose_recipe_text", import_regular_before_prose_write)
        result = import_manifest(candidate_store, prose, prose=True)
        assert result["imported"] == 0
        assert result["errors"] == [{"line": 1, "error": "prose import requires an isolated candidate database"}]
        rows = candidate_store.connection.execute("SELECT pipeline_version FROM tasks").fetchall()
        assert [row[0] for row in rows] == ["t05-import-1.0"]
    finally:
        candidate_store.close()
        regular_store.close()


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


def test_explicit_publisher_aliases_do_not_collapse_unrelated_hosts():
    assert publisher_identity("https://home.meishichina.com/recipe/1") == (
        "meishichina.com", "explicit_platform_alias"
    )
    assert publisher_identity("https://m.meishichina.com/recipe/2") == (
        "meishichina.com", "explicit_platform_alias"
    )
    assert publisher_identity("https://alice.example.co.uk/a") == (
        "alice.example.co.uk", "host_only_unverified"
    )
    assert publisher_identity("https://bob.example.co.uk/b") == (
        "bob.example.co.uk", "host_only_unverified"
    )
    assert publisher_identity("https://alice.github.io/a") == (
        "alice.github.io", "host_only_unverified"
    )
    assert publisher_identity("https://bob.github.io/b") == (
        "bob.github.io", "host_only_unverified"
    )


@pytest.mark.parametrize("include_other", [False, True])
def test_two_platform_mirrors_count_as_one_and_reuse_cached_search(tmp_path, include_other):
    urls = ["https://home.meishichina.com/recipe/1", "https://m.meishichina.com/recipe/2"]
    requests = []

    def handler(request):
        requests.append(request.url.path)
        results = [
            {"url": urls[0], "content": BODY}, {"url": urls[1], "content": BODY2},
        ]
        if include_other:
            results.append({"url": "https://independent.example.org/recipe/3",
                            "content": BODY2})
        return httpx.Response(200, json={"results": results})

    db = store(tmp_path)
    client = DeepSeekClient("fake", httpx.MockTransport(handler),
                            gate=DomainGate(interval_seconds=0))
    collector = Collector(db, client, CallBudget(1, 0.001, simulated=True), "license")
    try:
        first = collector.collect("same-platform", "菜")
        second = collector.collect("same-platform", "菜")
        expected_status = "succeeded" if include_other else "insufficient"
        expected_count = 2 if include_other else 1
        assert first["status"] == second["status"] == expected_status
        assert first["source_count"] == second["source_count"] == expected_count
        assert first["publisher_groups"][0]["basis"] == "explicit_platform_alias"
        assert requests == ["/v1/tools/search"]
        assert db.connection.execute(
            "SELECT count(*) FROM collection_outcomes WHERE detail='same_publisher'"
        ).fetchone()[0] == (1 if include_other else 2)
    finally:
        client.close()
        db.close()


def test_legacy_succeeded_same_publisher_is_reconciled_without_deleting_receipts(tmp_path):
    urls = ["https://home.meishichina.com/recipe/1", "https://m.meishichina.com/recipe/2"]
    db = store(tmp_path)
    now = datetime.now(timezone.utc)
    for url, body in zip(urls, (BODY, BODY2), strict=True):
        source_id = "url-" + hashlib.sha256(url.encode()).hexdigest()[:24]
        db.import_source(SourceInput(source_id=source_id, family_id=source_id, url=url,
                                     fetched_at=now, license_basis="test license", raw_text=body))
    def no_network(_request):
        raise AssertionError("legacy cache reconciliation must not call the API")

    class LocalTransport(httpx.BaseTransport):
        def handle_request(self, request):
            return no_network(request)

    client = DeepSeekClient("fake", LocalTransport(), gate=DomainGate(interval_seconds=0))
    collector = Collector(db, client, CallBudget(1, 0.001, allow_paid=True), "test license")
    try:
        ledger = collector.ledger
        ledger.start("legacy", "菜", collector.mode)
        ledger.save_search("legacy", collector.mode, "菜", [
            {"url": urls[0], "content": BODY}, {"url": urls[1], "content": BODY2},
        ])
        for url in urls:
            source_id = "url-" + hashlib.sha256(url.encode()).hexdigest()[:24]
            ledger.outcome("legacy", collector.mode, url, source_id, "search_content")
        ledger.finish("legacy", "succeeded")
        assert len(ledger.completed_groups("legacy", collector.mode)) == 1
        result = collector.collect("legacy", "菜")
        assert result["status"] == "insufficient" and result["source_count"] == 1
        assert result["paid_calls"] == 0
        assert result["recounted_legacy_success"] is True
        assert db.connection.execute(
            "SELECT count(*) FROM collection_outcomes WHERE outcome='search_content'"
        ).fetchone()[0] == 2
        assert db.connection.execute("SELECT count(*) FROM sources").fetchone()[0] == 2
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


def test_empty_markdown_ingredient_heading_does_not_borrow_food_from_steps():
    body = ("# 自编葱饼\n### 食材明细\n\n### 葱饼的做法步骤\n"
            "- 1将面粉加入清水搅拌，再揉成面团。\n"
            "- 2把香葱切碎，放入面团再次揉匀。\n"
            "- 3锅中加油，放入面饼煎熟后取出。\n"
            "这段自编记录用于验证步骤中的食物词不能填补空白材料区。\n")
    with pytest.raises(ValueError, match="missing_ingredients_section"):
        full_recipe_text(body)


def test_markdown_ingredient_table_needs_data_row():
    prefix = "# 自编豆腐汤\n## 食材明细\n| 食材 | 数量 |\n| --- | --- |\n"
    steps = ("## 操作\n1. 把豆腐切块，放入锅中煮熟。\n"
             "2. 加入清水后继续炖煮，再盛入碗中。\n"
             "这段自编记录仅用于验证表格材料的完整性。\n")
    with pytest.raises(ValueError, match="missing_ingredients_section"):
        full_recipe_text(prefix + steps)
    complete = prefix + "| 豆腐 | 2 块 |\n" + steps
    assert full_recipe_text(complete) == complete


def test_nested_markdown_material_heading_cannot_be_empty():
    body = ("# 自编菜谱\n## 材料\n### 主料\n\n### 配料\n- 香葱 2 根\n"
            "## 操作\n1. 把香葱切碎后放入锅中炒香。\n"
            "2. 加入清水继续煮熟，再盛入碗中。\n"
            "这段自编记录只用于测试主料栏为空时不能通过。\n")
    with pytest.raises(ValueError, match="missing_ingredients_section"):
        full_recipe_text(body)


def test_wiki_step_mentioning_seasoning_is_not_an_empty_markdown_heading():
    body = ("==原料==\n* 豆腐 2 块\n* 料酒 1 勺\n==做法==\n"
            "# 先把豆腐切成块，再放入锅中。\n"
            "# 用料酒调味，加水煮开后盛出。\n"
            "这段自编文字用于验证 Wiki 操作行不会被当作 Markdown 材料标题。\n")
    assert full_recipe_text(body) == body


def test_structured_main_or_side_ingredient_field_counts_as_full_body():
    for heading in ("主料", "配料"):
        body = (f"{heading}：豆腐一块，蘑菇两朵。\n"
                "#先把豆腐切成小块，再把蘑菇切片。\n"
                "#锅中放入豆腐和蘑菇，加入清水煮开。\n"
                "#继续炖到汤汁变浓，盛入碗中即可。\n"
                "这段自编文本包含明确列表和连续的制作操作。")
        assert len(body) >= 80
        assert full_recipe_text(body) == body


def test_unstructured_main_ingredient_mention_does_not_unlock_full_body():
    body = ("这是一段自编摘要，其中提到了主料这个词，却没有列出任何成分清单。\n"
            "先切开，再放入锅中煮，随后加入其他东西继续炖，最后装盘。\n"
            "这段话故意写得足够长，以确保拒绝原因来自缺少结构化的配料栏，而不是正文长度门槛。")
    assert len(body) >= 80
    with pytest.raises(ValueError, match="missing_ingredients_section"):
        full_recipe_text(body)
    empty_field = ("主料：\n" + "先切开，再放入锅中煮，随后加入清水继续炖，最后装盘。" * 3)
    with pytest.raises(ValueError, match="missing_ingredients_section"):
        full_recipe_text(empty_field)


def test_structured_ingredient_branch_rejects_placeholders_and_navigation_prose():
    navigation = ("这是一条目录页介绍，不列出任何食品、数量或连续操作。"
                  "读者可以切换分类，再加入收藏，随后查看更多文章；内容只是导航摘要。") * 2
    for value in ("待补充", "点击查看完整配方"):
        with pytest.raises(ValueError, match="missing_ingredients_section"):
            full_recipe_text(f"主料：{value}\n{navigation}")
    with pytest.raises(ValueError, match="missing_cooking_steps"):
        full_recipe_text("主料：豆腐一块，蘑菇两朵。\n" + navigation)


def test_structured_ingredient_branch_rejects_navigation_list_as_cooking_steps():
    intro = ("主料：豆腐一块\n这是一条目录页摘要，只提供索引和跳转。"
             "没有食谱正文，读者需要另外查找详细制作过程。\n")
    footer = "\n本页面仅是栏目导航，请转到其他页面查看完整内容。"
    for steps in ("#切换分类\n#加入收藏", "## 操作\n1. 切换分类\n2. 加入收藏"):
        with pytest.raises(ValueError, match="missing_cooking_steps"):
            full_recipe_text(intro + steps + footer)


def test_structured_ingredient_branch_accepts_cooking_numbered_steps():
    body = ("配料：豆腐一块，蘑菇两朵。\n## 操作\n"
            "1. 先把豆腐切成小块，再把蘑菇洗净切片。\n"
            "2. 锅中加入豆腐和蘑菇，倒入清水煮开。\n"
            "3. 继续炖到汤汁变浓，再装入碗中。\n"
            "这段自编记录包含完整的连续操作顺序。")
    assert full_recipe_text(body) == body
