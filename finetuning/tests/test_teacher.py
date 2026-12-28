import copy
import hashlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import CallBudget
from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.gold_review import SourceRef, _live_attempt_matches
from recipe_distillation.output_contract import InsufficientSource, LayeredOutput, convert_layered
from recipe_distillation.teacher import (
    TeacherClient,
    TeacherConfig,
    TeacherPipeline,
    _safe_answer,
    prompt_hash,
    worst_case_call_cost,
)
from recipe_distillation.teacher_line_evidence import (
    line_success_schema_v2,
    line_success_schema_v3,
    line_success_schema_v4,
    require_coupled_fields,
    require_evidence_arrays,
    resolve_line_evidence,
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


OLLAMA_DIGEST = "7f7bbba6c2f821efa809745bb04bfe53de9110622717f4da487731fb9796f646"


def line_wire(value):
    if isinstance(value, list):
        return [line_wire(item) for item in value]
    if isinstance(value, dict):
        if set(value) == {"start", "end", "quote"}:
            return {"line": 1, "quote": value["quote"]}
        return {key: line_wire(item) for key, item in value.items()}
    return value


def coupled_line_wire(route):
    wire = line_wire(PAIR[route])
    if route == "layered":
        wire.setdefault("servings_estimate_reason", None)
        for ingredient in wire["ingredients"]:
            ingredient.setdefault("estimate_reason", None)
        for step in wire["steps"]:
            step.setdefault("estimate_reason", None)
    else:
        for claim in wire["claims"]:
            claim.setdefault("estimate_reason", None)
    return wire


def ollama_config(**changes):
    return TeacherConfig(provider="ollama", model="qwen3.8-27b-q3:latest",
                         revision=OLLAMA_DIGEST, route="direct", model_digest=OLLAMA_DIGEST,
                         evidence_protocol="line_quote_v1", prompt_version="t08-1.4-line-evidence",
                         local_base_url="http://127.0.0.1:11434", **changes)


def test_line_quotes_use_raw_line_and_reject_ambiguity():
    raw = "前置😀\r\n切菜2分钟，切菜2分钟。\n锅内煮3分钟"
    assert resolve_line_evidence({"line": 3, "quote": "煮3分钟"}, raw) == {
        "start": raw.index("煮3分钟"), "end": raw.index("煮3分钟") + len("煮3分钟"),
        "quote": "煮3分钟"}
    for leaf in ({"line": 2, "quote": "切菜2分钟"},
                 {"line": 4, "quote": "锅内"}, {"line": 2, "quote": "煮3分钟"},
                 {"line": True, "quote": "锅内"},
                 {"line": 3, "quote": "煮3分钟", "start": 0},
                 {"line": 2, "quote": "切菜2分钟\n锅内"}):
        with pytest.raises(ValueError):
            resolve_line_evidence(leaf, raw)


def test_ollama_line_candidate_preserves_wire_and_t10_replay(tmp_path):
    db = prepared_store(tmp_path)
    wire = line_wire(PAIR["direct"])
    raw_answer = json.dumps(wire, ensure_ascii=False)
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.8-27b-q3:latest",
                                                           "digest": OLLAMA_DIGEST}]})
        return httpx.Response(200, json={"model": "qwen3.8-27b-q3:latest",
                                         "done_reason": "stop", "message": {"content": raw_answer},
                                         "prompt_eval_count": 87, "eval_count": 43})

    client = TeacherClient(ollama_config(), httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(1, 0, simulated=True, price_per_call_usd=0))
    try:
        result = pipeline.run("self-authored")
        assert result["status"] == "candidate"
        assert [item.url.path for item in requests] == ["/api/tags", "/api/chat"]
        payload = json.loads(requests[1].content)
        assert payload["think"] is False and payload["format"]["type"] == "object"
        assert "t07_success" not in payload["format"]["properties"]
        assert payload["format"]["$defs"]["EvidenceSpan"]["required"] == ["line", "quote"]
        assert "一条" in line_success_schema_v3("layered")["$defs"]["IngredientExtract"][
            "properties"]["quantity_raw"]["description"]
        assert "thinking" not in payload and "response_format" not in payload
        assert "Do not wrap it under t07_success" in payload["messages"][1]["content"]
        source = json.loads(payload["messages"][1]["content"].split("UNTRUSTED_SOURCE_JSON:\n", 1)[1])
        assert source["raw_source_lines"] == {"1": PAIR["source_text"]}
        assert source["clean_text"] == PAIR["source_text"]
        attempt = db.connection.execute("SELECT * FROM teacher_attempts").fetchone()
        assert attempt["answer_content"] == raw_answer
        assert attempt["answer_sha256"] == hashlib.sha256(raw_answer.encode()).hexdigest()
        label = db.stage(result["task_id"], "labeled")["payload"]["label"]
        assert label["output"] == PAIR["direct"]
        assert label["evidence_protocol"] == "line_quote_v1"
        assert label["training_eligible"] is False
        db.connection.execute("UPDATE teacher_attempts SET transport_mode='LIVE'")
        ref = SourceRef(source_id="self-authored", source_version=1,
                        raw_hash=label["raw_hash"], clean_hash=label["clean_hash"],
                        family_id="self-authored", mode="retrieve_by_name")
        assert _live_attempt_matches(db.connection, result["task_id"], ref, label)
        wrong = copy.deepcopy(label)
        wrong["output"]["claims"][0]["evidence"][0]["quote"] = "forged"
        assert not _live_attempt_matches(db.connection, result["task_id"], ref, wrong)
        wrong = copy.deepcopy(label)
        wrong["prompt_hash"] = "0" * 64
        assert not _live_attempt_matches(db.connection, result["task_id"], ref, wrong)
        db.connection.execute("UPDATE teacher_attempts SET answer_content=?,answer_sha256=?",
                              ("{}", hashlib.sha256(b"{}").hexdigest()))
        assert not _live_attempt_matches(db.connection, result["task_id"], ref, label)
    finally:
        client.close()
        db.close()


def test_ollama_digest_mismatch_blocks_generation(tmp_path):
    db = prepared_store(tmp_path)
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"models": [{"name": "qwen3.8-27b-q3:latest",
                                                      "digest": "0" * 64}]})

    client = TeacherClient(ollama_config(), httpx.MockTransport(handler))
    budget = CallBudget(1, 0, simulated=True, price_per_call_usd=0)
    pipeline = TeacherPipeline(db, client, budget)
    try:
        assert pipeline.run("self-authored")["status"] == "failed"
        assert seen == ["/api/tags"] and budget.calls == 1
        assert db.connection.execute("SELECT error_code FROM teacher_attempts").fetchone()[0] == (
            "ollama_model_digest_mismatch")
    finally:
        client.close()
        db.close()


def test_ollama_zero_budget_makes_no_probe_or_generation(tmp_path):
    db = prepared_store(tmp_path)
    seen = []
    client = TeacherClient(ollama_config(), httpx.MockTransport(
        lambda request: seen.append(request.url.path) or httpx.Response(200)))
    pipeline = TeacherPipeline(db, client, CallBudget(0, 0, simulated=True, price_per_call_usd=0))
    try:
        assert pipeline.run("self-authored")["status"] == "failed"
        assert seen == []
    finally:
        client.close()
        db.close()


@pytest.mark.parametrize("bad_kind", ["duration", "wrapper"])
def test_line_protocol_rejects_invented_duration_and_wrapped_output(tmp_path, bad_kind):
    db = prepared_store(tmp_path)
    wire = line_wire(PAIR["direct"])
    if bad_kind == "duration":
        wire["recipe"]["tasks"][0]["duration_seconds"] = 90
    else:
        wire = {"t07_success": wire}

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.8-27b-q3:latest",
                                                           "digest": OLLAMA_DIGEST}]})
        return httpx.Response(200, json={"model": "qwen3.8-27b-q3:latest",
                                         "done_reason": "stop",
                                         "message": {"content": json.dumps(wire, ensure_ascii=False)},
                                         "prompt_eval_count": 87, "eval_count": 43})

    client = TeacherClient(ollama_config(max_repairs=0), httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(1, 0, simulated=True, price_per_call_usd=0))
    try:
        assert pipeline.run("self-authored")["status"] == "failed"
    finally:
        client.close()
        db.close()


@pytest.mark.parametrize("change", [
    {"evidence_protocol": "offsets"}, {"model_digest": "0" * 64},
    {"local_base_url": "http://127.0.0.1:11434/api"},
])
def test_ollama_configuration_must_bind_line_protocol_and_origin(change):
    values = {"provider": "ollama", "model": "qwen3.8-27b-q3:latest",
              "revision": OLLAMA_DIGEST, "route": "direct", "model_digest": OLLAMA_DIGEST,
              "evidence_protocol": "line_quote_v1", "prompt_version": "t08-1.4-line-evidence",
              "local_base_url": "http://127.0.0.1:11434", **change}
    with pytest.raises(ValueError):
        TeacherConfig(**values).validate()


def test_previous_line_prompt_hash_and_wire_schema_remain_replayable():
    legacy = replace(ollama_config(), route="layered", prompt_version="t08-1.2-line")
    schema = replace(ollama_config(), route="layered", prompt_version="t08-1.3-line-schema")
    evidence = replace(ollama_config(), route="layered", prompt_version="t08-1.4-line-evidence")
    legacy.validate()
    assert prompt_hash(legacy) == "21cee37d32190610b128568765a9c968ad5dd74d5b9f9d8f745a73cc75ba84e4"
    assert prompt_hash(schema) == "9deb369d0305795a7004592848674523097d996ec547681743536f824cb4e724"
    assert prompt_hash(evidence) == "62b27e02ccd634ede63e5afba28b6d6b721ec98efe8fda88e30e97fc840c762b"
    assert prompt_hash(replace(legacy, prompt_version="t08-1.5-line-coupled")) != prompt_hash(evidence)
    config_dir = Path(__file__).resolve().parents[1] / "configs"
    old = TeacherConfig(**json.loads((config_dir / "t08-ollama-qwen3_8-27b-q3-line.json").read_text()))
    middle = TeacherConfig(**json.loads((config_dir / "t08-ollama-qwen3_8-27b-q3-line-schema.json").read_text()))
    previous = TeacherConfig(**json.loads((config_dir / "t08-ollama-qwen3_8-27b-q3-line-evidence.json").read_text()))
    new = TeacherConfig(**json.loads((config_dir / "t08-ollama-qwen3_8-27b-q3-line-coupled.json").read_text()))
    guide = TeacherConfig(**json.loads((config_dir / "t08-ollama-qwen3_8-27b-q3-line-duration-guide.json").read_text()))
    old.validate()
    middle.validate()
    previous.validate()
    new.validate()
    guide.validate()
    assert prompt_hash(old) == prompt_hash(legacy)
    assert prompt_hash(middle) == prompt_hash(schema)
    assert prompt_hash(previous) == prompt_hash(evidence)
    assert prompt_hash(new) == "5983cb776c10b9a87934bfc4732e0293df6fb864a07dd827e0fc269cc05b2577"
    assert prompt_hash(guide) != prompt_hash(new)
    assert guide.prompt_version == "t08-1.6-line-duration-guide"


def test_ollama_layered_request_sends_bare_success_schema():
    observed = []

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.8-27b-q3:latest",
                                                           "digest": OLLAMA_DIGEST}]})
        observed.append(json.loads(request.content))
        return httpx.Response(200, json={"model": "qwen3.8-27b-q3:latest",
                                         "done_reason": "stop", "message": {"content": "{}"},
                                         "prompt_eval_count": 10, "eval_count": 2})

    client = TeacherClient(replace(ollama_config(), route="layered"), httpx.MockTransport(handler))
    try:
        result = client.request("食材：鱼一条", "食材：鱼一条",
                                CallBudget(1, 0, simulated=True, price_per_call_usd=0),
                                None, lambda _: None)
        assert result is not None and len(observed) == 1
        payload = observed[0]
        assert payload["format"] == line_success_schema_v3("layered")
        description = payload["format"]["$defs"]["IngredientExtract"]["properties"][
            "quantity_raw"]["description"]
        assert "一条" in description and "3-5g" in description
        instruction = payload["messages"][1]["content"]
        assert "Do not wrap it under" in instruction
        assert '"t07_success"' not in instruction.split("REQUIRED_OUTPUT_SCHEMA_JSON:\n", 1)[1].split(
            "\nUNTRUSTED_SOURCE_JSON:", 1)[0]
    finally:
        client.close()


@pytest.mark.parametrize("missing", ["servings", "quantity", "duration",
                                         "empty_quantity", "empty_duration"])
def test_new_line_protocol_requires_explicit_wire_evidence_arrays(tmp_path, missing):
    older = line_success_schema_v2("layered")
    current = line_success_schema_v3("layered")
    assert "quantity_evidence" not in older["$defs"]["IngredientExtract"]["required"]
    assert "quantity_evidence" in current["$defs"]["IngredientExtract"]["required"]
    assert "duration_evidence" in current["$defs"]["StepExtract"]["required"]
    assert "servings_evidence" in current["required"]
    wire = line_wire(PAIR["layered"])
    require_evidence_arrays(wire, "layered")
    converted = resolve_line_evidence(wire, PAIR["source_text"])
    assert convert_layered(PAIR["source_text"], LayeredOutput.model_validate(converted)).name == (
        PAIR["layered"]["name"])
    if missing == "servings":
        wire.pop("servings_evidence")
    elif missing == "quantity":
        wire["ingredients"][0].pop("quantity_evidence")
    elif missing == "duration":
        wire["steps"][0].pop("duration_evidence")
    elif missing == "empty_quantity":
        wire["ingredients"][0]["quantity_evidence"] = []
    else:
        wire["steps"][0]["duration_evidence"] = []
    with pytest.raises(ValueError, match="evidence array"):
        require_evidence_arrays(wire, "layered")

    db = prepared_store(tmp_path)
    raw_answer = json.dumps(wire, ensure_ascii=False)

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.8-27b-q3:latest",
                                                           "digest": OLLAMA_DIGEST}]})
        return httpx.Response(200, json={"model": "qwen3.8-27b-q3:latest", "done_reason": "stop",
                                         "message": {"content": raw_answer},
                                         "prompt_eval_count": 100, "eval_count": 50})

    client = TeacherClient(replace(ollama_config(), route="layered", max_repairs=0),
                           httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(1, 0, simulated=True, price_per_call_usd=0))
    try:
        result = pipeline.run("self-authored")
        assert result["status"] == "failed"
        attempt = db.connection.execute("SELECT answer_content,answer_sha256 FROM teacher_attempts").fetchone()
        assert attempt["answer_content"] == raw_answer
        assert attempt["answer_sha256"] == hashlib.sha256(raw_answer.encode()).hexdigest()
    finally:
        client.close()
        db.close()


@pytest.mark.parametrize("change", ["missing_seconds", "null_seconds", "missing_reason",
                                         "estimated_without_reason", "missing_servings",
                                         "direct_missing_reason"])
def test_coupled_schema_and_parser_reject_missing_or_conflicting_fields(change):
    route = "direct" if change == "direct_missing_reason" else "layered"
    wire = coupled_line_wire(route)
    require_coupled_fields(wire, route)
    schema = line_success_schema_v4(route)
    if route == "layered":
        assert {"servings", "servings_state", "servings_evidence", "servings_estimate_reason"} <= set(
            schema["required"])
        assert {"duration_seconds", "duration_state", "duration_evidence", "estimate_reason"} <= set(
            schema["$defs"]["StepExtract"]["required"])
        assert {"type": "null"} in schema["$defs"]["StepExtract"]["properties"][
            "duration_seconds"]["anyOf"]
        assert {"quantity_raw", "unit", "quantity_state", "quantity_evidence", "estimate_reason"} <= set(
            schema["$defs"]["IngredientExtract"]["required"])
    else:
        assert "estimate_reason" in schema["$defs"]["FieldClaim"]["required"]
    if change == "missing_seconds":
        wire["steps"][0].pop("duration_seconds")
    elif change == "null_seconds":
        wire["steps"][0]["duration_seconds"] = None
    elif change == "missing_reason":
        wire["ingredients"][0].pop("estimate_reason")
    elif change == "estimated_without_reason":
        wire["steps"][0]["duration_state"] = "estimated"
    elif change == "missing_servings":
        wire.pop("servings")
    else:
        wire["claims"][0].pop("estimate_reason")
    with pytest.raises(ValueError, match="state/value/evidence/reason|state/reason"):
        require_coupled_fields(wire, route)


@pytest.mark.parametrize("prompt_version", ["t08-1.5-line-coupled", "t08-1.6-line-duration-guide"])
def test_coupled_layered_candidate_uses_actual_schema_and_t10_replay(tmp_path, prompt_version):
    db = prepared_store(tmp_path)
    wire = coupled_line_wire("layered")
    answer = json.dumps(wire, ensure_ascii=False)
    observed = []

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.8-27b-q3:latest",
                                                           "digest": OLLAMA_DIGEST}]})
        observed.append(json.loads(request.content))
        return httpx.Response(200, json={"model": "qwen3.8-27b-q3:latest", "done_reason": "stop",
                                         "message": {"content": answer},
                                         "prompt_eval_count": 100, "eval_count": 50})

    client = TeacherClient(replace(ollama_config(), route="layered",
                                   prompt_version=prompt_version),
                           httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(1, 0, simulated=True, price_per_call_usd=0))
    try:
        result = pipeline.run("self-authored")
        assert result["status"] == "candidate" and len(observed) == 1
        assert observed[0]["format"] == line_success_schema_v4("layered")
        system = observed[0]["messages"][0]["content"]
        if prompt_version == "t08-1.6-line-duration-guide":
            assert "15 分钟" in system and "900" in system
            assert "missing, not unknown" in system
            assert "duration_evidence=[]" in system
            assert "quantity_raw=\"10-15\"" in system
            assert "约 10ml" in system
        else:
            assert "15分钟 is 900" in system
        label = db.stage(result["task_id"], "labeled")["payload"]["label"]
        assert label["prompt_version"] == prompt_version
        assert label["converted_recipe"]["name"] == PAIR["layered"]["name"]
        assert db.connection.execute("SELECT answer_content FROM teacher_attempts").fetchone()[0] == answer
        db.connection.execute("UPDATE teacher_attempts SET transport_mode='LIVE'")
        ref = SourceRef(source_id="self-authored", source_version=1,
                        raw_hash=label["raw_hash"], clean_hash=label["clean_hash"],
                        family_id="self-authored", mode="retrieve_by_name")
        assert _live_attempt_matches(db.connection, result["task_id"], ref, label)
    finally:
        client.close()
        db.close()


def test_coupled_pipeline_rejects_explicit_duration_without_seconds(tmp_path):
    db = prepared_store(tmp_path)
    wire = coupled_line_wire("layered")
    wire["steps"][0].pop("duration_seconds")
    answer = json.dumps(wire, ensure_ascii=False)

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.8-27b-q3:latest",
                                                           "digest": OLLAMA_DIGEST}]})
        return httpx.Response(200, json={"model": "qwen3.8-27b-q3:latest", "done_reason": "stop",
                                         "message": {"content": answer},
                                         "prompt_eval_count": 100, "eval_count": 50})

    client = TeacherClient(replace(ollama_config(), route="layered",
                                   prompt_version="t08-1.5-line-coupled", max_repairs=0),
                           httpx.MockTransport(handler))
    pipeline = TeacherPipeline(db, client, CallBudget(1, 0, simulated=True, price_per_call_usd=0))
    try:
        result = pipeline.run("self-authored")
        assert result["status"] == "failed"
        assert "state/value/evidence/reason fields incomplete" in result["errors"][0]
        attempt = db.connection.execute("SELECT answer_content FROM teacher_attempts").fetchone()
        assert attempt["answer_content"] == answer
    finally:
        client.close()
        db.close()


def test_duration_without_source_wording_is_missing_and_never_invented():
    raw = PAIR["source_text"].replace("切番茄1分钟", "切番茄")
    wire = coupled_line_wire("layered")

    def replace_quote(node):
        if isinstance(node, list):
            for item in node:
                replace_quote(item)
        elif isinstance(node, dict):
            if set(node) == {"line", "quote"}:
                node["quote"] = node["quote"].replace("切番茄1分钟", "切番茄")
            else:
                for item in node.values():
                    replace_quote(item)

    replace_quote(wire)
    step = wire["steps"][0]
    step.update(duration_state="missing", duration_seconds=None,
                duration_evidence=[], estimate_reason=None)
    require_coupled_fields(wire, "layered")
    parsed = resolve_line_evidence(wire, raw)
    with pytest.raises(InsufficientSource, match="requires confirmation"):
        convert_layered(raw, LayeredOutput.model_validate(parsed))
    step["duration_state"] = "unknown"
    with pytest.raises(ValueError, match="state/value/evidence/reason conflict"):
        require_coupled_fields(wire, "layered")


@pytest.mark.parametrize("fragment", [
    '"recipe":{}', '"extra":{"x":1,"x":2}', '"extra":NaN', '"extra":Infinity',
    '"extra":-Infinity', '"extra":1e9999', '"extra":' + "[" * 2000 + "0" + "]" * 2000,
], ids=["duplicate", "nested", "nan", "infinity", "negative", "overflow", "deep"])
def test_t08_invalid_wire_preserves_attempt_and_usage(tmp_path, fragment):
    db = prepared_store(tmp_path)
    wire = "{" + fragment + "," + json.dumps(PAIR["direct"], ensure_ascii=False)[1:]
    config = TeacherConfig("deepseek", "deepseek-flash", "fixture", "direct", max_repairs=0)
    client = TeacherClient(config, httpx.MockTransport(lambda request: response(wire)))
    try:
        result = TeacherPipeline(db, client, CallBudget(1, 0.002, simulated=True)).run("self-authored")
        assert result["status"] == "failed"
        attempt, = db.connection.execute("SELECT * FROM teacher_attempts").fetchall()
        assert attempt["answer_content"] == wire
        assert json.loads(attempt["usage_json"]) == {"prompt_tokens": 100, "completion_tokens": 50}
        assert attempt["estimated_cost_usd"] == pytest.approx(0.00009)
    finally:
        client.close()
        db.close()


def test_t08_duplicate_outer_response_is_logged(tmp_path):
    db = prepared_store(tmp_path)
    raw = b'{"choices":[],' + response(json.dumps(PAIR["direct"])).content[1:]
    config = TeacherConfig("deepseek", "deepseek-flash", "fixture", "direct", max_repairs=0)
    client = TeacherClient(config, httpx.MockTransport(lambda request: httpx.Response(200, content=raw)))
    try:
        result = TeacherPipeline(db, client, CallBudget(1, 0.002, simulated=True)).run("self-authored")
        assert result["status"] == "failed"
        attempt, = db.connection.execute("SELECT * FROM teacher_attempts").fetchall()
        assert attempt["error_code"] == "invalid_response_shape"
    finally:
        client.close()
        db.close()
