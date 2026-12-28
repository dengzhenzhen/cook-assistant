"""Independent adversarial checks for T08 line evidence and opt-in Ollama."""

import copy
import hashlib
import json
from pathlib import Path

import httpx
import pytest

from recipe_distillation.collection import CallBudget, RequestFailure
from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.gold_review import SourceRef, _live_attempt_matches
from recipe_distillation.teacher import TeacherClient, TeacherConfig, TeacherPipeline, prompt_hash
from recipe_distillation.teacher_line_evidence import (
    line_schema_json,
    line_success_schema_json_v2,
    line_success_schema_v2,
    line_success_schema_v3,
    line_success_schema_v4,
    numbered_raw_lines,
    require_coupled_fields,
    require_evidence_arrays,
    resolve_line_evidence,
)

PAIR = json.loads((Path(__file__).parents[2] / "examples/t07_pair.json").read_text())
DIGEST = "7f7bbba6c2f821efa809745bb04bfe53de9110622717f4da487731fb9796f646"
MODEL = "qwen3.8-27b-q3:latest"


def _config(**changes):
    data = {"provider": "ollama", "model": MODEL, "revision": DIGEST, "route": "direct",
            "model_digest": DIGEST, "evidence_protocol": "line_quote_v1",
            "prompt_version": "t08-1.2-line", "local_base_url": "http://127.0.0.1:11434",
            "max_http_attempts": 1, "max_repairs": 0}
    data.update(changes)
    return TeacherConfig(**data)


def _wire(node):
    if isinstance(node, list):
        return [_wire(item) for item in node]
    if isinstance(node, dict):
        if set(node) == {"start", "end", "quote"}:
            return {"line": 1, "quote": node["quote"]}
        return {key: _wire(item) for key, item in node.items()}
    return node


def _store(tmp_path):
    store = DataStore(tmp_path / "qa-t08.sqlite")
    source = SourceInput(source_id="qa-t08", family_id="qa-t08",
                         url="https://example.invalid/qa-t08",
                         fetched_at="2026-12-10T00:00:00Z",
                         license_basis="Self-authored QA fixture", raw_text=PAIR["source_text"])
    store.import_source(source)
    task = store.create_task("qa-t08", 1, TaskMode.RETRIEVE_BY_NAME, "t05-qa")
    assert store.claim_stage(task, "clean")
    store.complete_stage(task, "clean", {"text": PAIR["source_text"]})
    return store


def test_unicode_crlf_offsets_refer_to_raw_python_codepoints():
    raw = "前😀\r\n第二 e\u0301 米2克\r\n第三米2克"
    assert numbered_raw_lines(raw) == {1: "前😀", 2: "第二 e\u0301 米2克", 3: "第三米2克"}
    for line, quote in ((1, "😀"), (2, "e\u0301 米2克"), (3, "米2克")):
        result = resolve_line_evidence({"line": line, "quote": quote}, raw)
        assert raw[result["start"]:result["end"]] == quote
        assert result["start"] == raw.index(quote, raw.index(numbered_raw_lines(raw)[line]))
    assert resolve_line_evidence({"line": 3, "quote": "米2克"}, raw)["start"] > raw.index("米2克")


@pytest.mark.parametrize("leaf", [
    {"line": 0, "quote": "米"}, {"line": -1, "quote": "米"},
    {"line": 3, "quote": "米"}, {"line": True, "quote": "米"},
    {"line": 1.0, "quote": "米"}, {"line": 1, "quote": "不存在"},
    {"line": 1, "quote": "米\n第二"}, {"line": 1, "quote": "米\r\n第二"},
    {"line": 1, "quote": "米", "start": 0}, {"line": 1, "quote": " "},
])
def test_invalid_line_references_fail_closed(leaf):
    with pytest.raises(ValueError):
        resolve_line_evidence(leaf, "米米\r\n第二")


def test_repeated_quote_requires_disambiguating_context_on_same_line():
    raw = "米2克，米2克。\r\n米2克"
    with pytest.raises(ValueError, match="ambiguous"):
        resolve_line_evidence({"line": 1, "quote": "米2克"}, raw)
    first = resolve_line_evidence({"line": 1, "quote": "米2克，"}, raw)
    second = resolve_line_evidence({"line": 2, "quote": "米2克"}, raw)
    assert first["start"] == 0
    assert second["start"] == raw.index("米2克", 5)


def test_line_schema_requires_line_and_quote_without_offsets():
    schema = json.loads(line_schema_json("direct"))["t07_success"]
    evidence = schema["$defs"]["EvidenceSpan"]
    assert evidence["required"] == ["line", "quote"]
    assert evidence["additionalProperties"] is False
    assert "start" not in evidence["properties"]


def test_native_schema_is_bare_and_legacy_prompt_hash_stays_fixed():
    legacy = _config(route="layered")
    modern = _config(route="layered", prompt_version="t08-1.3-line-schema")
    legacy.validate()
    modern.validate()
    assert prompt_hash(legacy) == "21cee37d32190610b128568765a9c968ad5dd74d5b9f9d8f745a73cc75ba84e4"
    assert prompt_hash(modern) != prompt_hash(legacy)
    schema = line_success_schema_v2("layered")
    assert schema["type"] == "object"
    assert "t07_success" not in schema["properties"]
    assert {"output_version", "name", "ingredients", "steps"} <= set(schema["properties"])
    assert schema["$defs"]["EvidenceSpan"]["required"] == ["line", "quote"]
    assert json.loads(line_success_schema_json_v2("layered")) == schema
    assert "t07_success" in json.loads(line_schema_json("layered"))
    quantity = schema["$defs"]["IngredientExtract"]["properties"]["quantity_raw"]
    assert "一条" in quantity["description"] and "3-5g" in quantity["description"]
    configs = Path(__file__).parents[2] / "configs"
    old_artifact = TeacherConfig(**json.loads((configs /
        "t08-ollama-qwen3_8-27b-q3-line.json").read_text()))
    new_artifact = TeacherConfig(**json.loads((configs /
        "t08-ollama-qwen3_8-27b-q3-line-schema.json").read_text()))
    old_artifact.validate()
    new_artifact.validate()
    assert prompt_hash(old_artifact) == prompt_hash(legacy)
    assert prompt_hash(new_artifact) == prompt_hash(modern)


def test_zero_budget_blocks_ollama_probe_and_paid_fallback():
    seen = []
    client = TeacherClient(_config(), httpx.MockTransport(lambda request: seen.append(request) or
                                                          httpx.Response(500)))
    try:
        with pytest.raises(RequestFailure):
            client.request("自编", "自编", CallBudget(0, 0, simulated=True), None,
                           lambda _: pytest.fail("no attempt should be recorded"))
        assert not seen
    finally:
        client.close()


@pytest.mark.parametrize("bad_leaf", [
    {"line": 2, "quote": "番茄炒蛋"},
    {"line": 1, "quote": "不存在的原文"},
    {"line": 1, "quote": "番茄"},
])
def test_invalid_wire_line_evidence_archives_raw_attempt_without_candidate(tmp_path, bad_leaf):
    store = _store(tmp_path)
    wire = _wire(PAIR["direct"])
    wire["claims"][0]["evidence"][0] = bad_leaf
    raw_answer = json.dumps(wire, ensure_ascii=False)

    def respond(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        return httpx.Response(200, json={"model": MODEL, "done_reason": "stop",
                                         "message": {"content": raw_answer},
                                         "prompt_eval_count": 3, "eval_count": 4})

    client = TeacherClient(_config(), httpx.MockTransport(respond))
    try:
        result = TeacherPipeline(store, client, CallBudget(
            1, 0, simulated=True, price_per_call_usd=0,
        )).run("qa-t08")
        assert result["status"] == "failed", result
        assert store.stage(result["task_id"], "labeled")["status"] == "failed"
        attempts = store.connection.execute("SELECT answer_content FROM teacher_attempts").fetchall()
        assert len(attempts) == 1 and attempts[0][0] == raw_answer
    finally:
        client.close()
        store.close()


@pytest.mark.parametrize("missing", ["ingredient_amount", "step_duration"])
def test_native_schema_missing_explicit_evidence_rejects_candidate(tmp_path, missing):
    store = _store(tmp_path)
    wire = _wire(PAIR["layered"])
    if missing == "ingredient_amount":
        wire["ingredients"][0]["quantity_evidence"] = []
    else:
        wire["steps"][0]["duration_evidence"] = []
    raw_answer = json.dumps(wire, ensure_ascii=False)

    def respond(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        return httpx.Response(200, json={"model": MODEL, "done_reason": "stop",
                                         "message": {"content": raw_answer},
                                         "prompt_eval_count": 5, "eval_count": 7})

    client = TeacherClient(_config(route="layered", prompt_version="t08-1.3-line-schema"),
                           httpx.MockTransport(respond))
    try:
        result = TeacherPipeline(store, client, CallBudget(
            1, 0, simulated=True, price_per_call_usd=0,
        )).run("qa-t08")
        assert result["status"] == "failed", result
        assert store.stage(result["task_id"], "labeled")["status"] == "failed"
        attempt = store.connection.execute("SELECT answer_content FROM teacher_attempts").fetchone()
        assert attempt[0] == raw_answer
    finally:
        client.close()
        store.close()


def test_ollama_error_body_and_environment_key_are_not_archived(tmp_path, monkeypatch):
    sentinel = "qa-only-credential-sentinel"
    monkeypatch.setenv("COOK_DEEPSEEK_API_KEY", sentinel)
    store = _store(tmp_path)
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        return httpx.Response(500, text=f"api_key={sentinel}")

    client = TeacherClient(_config(), httpx.MockTransport(respond))
    try:
        result = TeacherPipeline(store, client, CallBudget(
            1, 0, simulated=True, price_per_call_usd=0,
        )).run("qa-t08")
        assert result["status"] == "failed"
        assert [request.url.path for request in requests] == ["/api/tags", "/api/chat"]
        assert not any("authorization" in request.headers for request in requests)
        assert sentinel not in "".join(str(row) for row in store.connection.iterdump())
    finally:
        client.close()
        store.close()


@pytest.mark.parametrize("prompt_version", [
    "t08-1.2-line", "t08-1.3-line-schema", "t08-1.4-line-evidence",
    "t08-1.5-line-coupled", "t08-1.6-line-duration-guide",
])
def test_ollama_raw_and_canonical_outputs_replay_in_t10(tmp_path, prompt_version):
    store = _store(tmp_path)
    wire = (_coupled_wire("direct") if prompt_version in {
        "t08-1.5-line-coupled", "t08-1.6-line-duration-guide"} else
            _wire(PAIR["direct"]))
    raw_answer = json.dumps(wire, ensure_ascii=False, separators=(",", ":"))
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        assert request.url.path == "/api/chat"
        return httpx.Response(200, json={"model": MODEL, "done_reason": "stop",
                                         "message": {"content": raw_answer},
                                         "prompt_eval_count": 11, "eval_count": 13})

    client = TeacherClient(_config(prompt_version=prompt_version), httpx.MockTransport(respond))
    try:
        result = TeacherPipeline(store, client, CallBudget(
            1, 0, simulated=True, price_per_call_usd=0,
        )).run("qa-t08")
        assert result["status"] == "candidate", result
        assert [request.url.path for request in requests] == ["/api/tags", "/api/chat"]
        assert not any("authorization" in request.headers for request in requests)
        payload = json.loads(requests[1].content)
        if prompt_version in {"t08-1.3-line-schema", "t08-1.4-line-evidence",
                              "t08-1.5-line-coupled", "t08-1.6-line-duration-guide"}:
            expected = (line_success_schema_v4("direct") if prompt_version in {
                "t08-1.5-line-coupled", "t08-1.6-line-duration-guide"} else
                        line_success_schema_v3("direct") if prompt_version ==
                        "t08-1.4-line-evidence" else line_success_schema_v2("direct"))
            assert payload["format"] == expected
            assert "Do not wrap it under" in payload["messages"][1]["content"]
            if prompt_version == "t08-1.6-line-duration-guide":
                assert "missing, not unknown" in payload["messages"][0]["content"]
                assert "duration_state missing" in payload["messages"][1]["content"]
                assert "约 10ml" in payload["messages"][0]["content"]
        else:
            assert payload["format"] == "json"
        attempt = store.connection.execute("SELECT * FROM teacher_attempts").fetchone()
        label = store.stage(result["task_id"], "labeled")["payload"]["label"]
        assert attempt["answer_content"] == raw_answer
        assert attempt["answer_sha256"] == hashlib.sha256(raw_answer.encode()).hexdigest()
        if prompt_version not in {"t08-1.5-line-coupled", "t08-1.6-line-duration-guide"}:
            assert label["output"] == PAIR["direct"]
        assert label["output"] != wire
        assert label["training_eligible"] is False
        assert label["provider_mode"] == "SIMULATED"
        assert label["prompt_version"] == prompt_version
        store.connection.execute("UPDATE teacher_attempts SET transport_mode='LIVE'")
        ref = SourceRef(source_id="qa-t08", source_version=1,
                        raw_hash=label["raw_hash"], clean_hash=label["clean_hash"],
                        family_id="qa-t08", mode="retrieve_by_name")
        assert _live_attempt_matches(store.connection, result["task_id"], ref, label)
        for tamper in ("output", "attempt_ids", "prompt_hash"):
            changed = copy.deepcopy(label)
            if tamper == "output":
                changed["output"]["claims"][0]["evidence"][0]["quote"] = "伪造"
            elif tamper == "attempt_ids":
                changed[tamper] = [999999]
            else:
                changed[tamper] = "0" * 64
            assert not _live_attempt_matches(store.connection, result["task_id"], ref, changed), tamper
    finally:
        client.close()
        store.close()


@pytest.mark.parametrize("route,place,state", [
    ("direct", "claims", "explicit"),
    ("layered", "ingredients", "explicit"),
    ("layered", "steps", "explicit"),
])
@pytest.mark.parametrize("mutation", ["missing", "empty", "wrong_type"])
def test_v3_explicit_evidence_arrays_fail_closed(route, place, state, mutation):
    wire = _wire(PAIR[route])
    if place == "claims":
        item, field = wire["claims"][0], "evidence"
    elif place == "ingredients":
        item, field = wire["ingredients"][0], "quantity_evidence"
    else:
        item, field = wire["steps"][0], "duration_evidence"
    assert item["state" if place == "claims" else
                "quantity_state" if place == "ingredients" else "duration_state"] == state
    if mutation == "missing":
        item.pop(field)
    else:
        item[field] = [] if mutation == "empty" else "[]"
    with pytest.raises(ValueError, match="evidence array"):
        require_evidence_arrays(wire, route)


def test_v3_schema_requires_arrays_and_preserves_v2_contract():
    layered = line_success_schema_v3("layered")
    assert "servings_evidence" in layered["required"]
    for name, field in (("IngredientExtract", "quantity_evidence"),
                        ("StepExtract", "duration_evidence")):
        assert field in layered["$defs"][name]["required"]
        assert field not in line_success_schema_v2("layered")["$defs"][name]["required"]
    direct = line_success_schema_v3("direct")
    assert "evidence" in direct["$defs"]["FieldClaim"]["required"]
    assert "evidence" not in line_success_schema_v2("direct")["$defs"]["FieldClaim"]["required"]


@pytest.mark.parametrize("mutation", ["missing", "empty"])
def test_v3_pipeline_rejects_explicit_claim_without_wire_evidence(tmp_path, mutation):
    store = _store(tmp_path)
    wire = _wire(PAIR["direct"])
    if mutation == "missing":
        wire["claims"][0].pop("evidence")
    else:
        wire["claims"][0]["evidence"] = []
    raw_answer = json.dumps(wire, ensure_ascii=False)

    def respond(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        return httpx.Response(200, json={"model": MODEL, "done_reason": "stop",
                                         "message": {"content": raw_answer},
                                         "prompt_eval_count": 5, "eval_count": 7})

    client = TeacherClient(_config(prompt_version="t08-1.4-line-evidence"),
                           httpx.MockTransport(respond))
    try:
        result = TeacherPipeline(store, client, CallBudget(
            1, 0, simulated=True, price_per_call_usd=0)).run("qa-t08")
        assert result["status"] == "failed"
        assert store.stage(result["task_id"], "labeled")["status"] == "failed"
        attempt = store.connection.execute(
            "SELECT answer_content,answer_sha256 FROM teacher_attempts").fetchone()
        assert attempt["answer_content"] == raw_answer
        assert attempt["answer_sha256"] == hashlib.sha256(raw_answer.encode()).hexdigest()
    finally:
        client.close()
        store.close()


def _coupled_wire(route):
    wire = _wire(PAIR[route])
    if route == "direct":
        for claim in wire["claims"]:
            claim["estimate_reason"] = None
    else:
        wire["servings_estimate_reason"] = None
        for ingredient in wire["ingredients"]:
            ingredient["estimate_reason"] = None
        for step in wire["steps"]:
            step["estimate_reason"] = None
    return wire


@pytest.mark.parametrize("case", [
    "missing_servings", "null_explicit_servings", "missing_unit", "missing_duration",
    "null_explicit_duration", "estimated_without_reason", "explicit_with_reason",
    "missing_with_evidence", "unknown_without_evidence", "missing_reason_key",
])
def test_v4_layered_state_value_evidence_reason_matrix(case):
    wire = _coupled_wire("layered")
    require_coupled_fields(wire, "layered")
    if case == "missing_servings":
        wire.pop("servings")
    elif case == "null_explicit_servings":
        wire["servings"] = None
    elif case == "missing_unit":
        wire["ingredients"][0].pop("unit")
    elif case == "missing_duration":
        wire["steps"][0].pop("duration_seconds")
    elif case == "null_explicit_duration":
        wire["steps"][0]["duration_seconds"] = None
    elif case == "estimated_without_reason":
        wire["steps"][0]["duration_state"] = "estimated"
    elif case == "explicit_with_reason":
        wire["steps"][0]["estimate_reason"] = "猜测"
    elif case == "missing_with_evidence":
        wire["steps"][0]["duration_state"] = "missing"
        wire["steps"][0]["duration_seconds"] = None
    elif case == "unknown_without_evidence":
        wire["ingredients"][0]["quantity_state"] = "unknown"
        wire["ingredients"][0]["quantity_raw"] = None
        wire["ingredients"][0]["quantity_evidence"] = []
    else:
        wire["ingredients"][0].pop("estimate_reason")
    with pytest.raises(ValueError, match="state/value/evidence/reason|evidence array"):
        require_coupled_fields(wire, "layered")


def test_v4_schema_requires_nullable_value_and_reason_but_old_schema_stays_old():
    current = line_success_schema_v4("layered")
    previous = line_success_schema_v3("layered")
    assert {"servings", "servings_state", "servings_evidence",
            "servings_estimate_reason"} <= set(current["required"])
    assert "servings_estimate_reason" not in previous["required"]
    for name, required in (("IngredientExtract", {"quantity_raw", "unit",
                                                   "quantity_state", "quantity_evidence",
                                                   "estimate_reason"}),
                           ("StepExtract", {"duration_seconds", "duration_state",
                                            "duration_evidence", "estimate_reason"})):
        assert required <= set(current["$defs"][name]["required"])
        assert "estimate_reason" not in previous["$defs"][name]["required"]
    assert {"type": "null"} in current["$defs"]["StepExtract"]["properties"][
        "duration_seconds"]["anyOf"]
    assert "estimate_reason" in line_success_schema_v4("direct")["$defs"]["FieldClaim"][
        "required"]


@pytest.mark.parametrize("mutation", ["missing_reason", "explicit_reason",
                                      "estimated_without_reason"])
def test_v4_direct_claim_reason_is_coupled_to_state(mutation):
    wire = _coupled_wire("direct")
    require_coupled_fields(wire, "direct")
    claim = wire["claims"][0]
    if mutation == "missing_reason":
        claim.pop("estimate_reason")
    elif mutation == "explicit_reason":
        claim["estimate_reason"] = "猜测"
    else:
        claim["state"] = "estimated"
    with pytest.raises(ValueError, match="state/value/evidence/reason|state/reason"):
        require_coupled_fields(wire, "direct")


@pytest.mark.parametrize("prompt_version", [
    "t08-1.2-line", "t08-1.3-line-schema", "t08-1.4-line-evidence",
    "t08-1.5-line-coupled", "t08-1.6-line-duration-guide",
])
def test_v4_preserves_previous_prompt_hashes(prompt_version):
    expected = {
        "t08-1.2-line": "21cee37d32190610b128568765a9c968ad5dd74d5b9f9d8f745a73cc75ba84e4",
        "t08-1.3-line-schema": "9deb369d0305795a7004592848674523097d996ec547681743536f824cb4e724",
        "t08-1.4-line-evidence": "62b27e02ccd634ede63e5afba28b6d6b721ec98efe8fda88e30e97fc840c762b",
        "t08-1.5-line-coupled": "5983cb776c10b9a87934bfc4732e0293df6fb864a07dd827e0fc269cc05b2577",
    }
    config = _config(route="layered", prompt_version=prompt_version)
    config.validate()
    digest = prompt_hash(config)
    if prompt_version in expected:
        assert digest == expected[prompt_version]
    else:
        assert digest not in expected.values()
