"""Independent T11 format and gate counterexamples; no real reviewed data."""

import hashlib
import json
import os
import sqlite3
from pathlib import Path

import pytest

import recipe_distillation.split_pack as pack_module
import recipe_distillation.teacher as teacher_module
from recipe_distillation.contract import TaskRequest
from recipe_distillation.gold_review import _request_hash
from recipe_distillation.response_schema import schema_hash, schema_json
from recipe_distillation.split_pack import (
    PackConfig,
    _challenge_gate,
    _coverage_gate,
    _gold_snapshot,
    _leakage_checks,
    _token_counts,
    alias_map,
    assign_families,
    build_examples,
    load_pinned_tokenizer,
    pack,
)
from recipe_distillation.training_protocol import (
    PROMPT_SHA256,
    SCHEMA_SHA256,
    SYSTEM_PROMPT,
    messages,
)


def pinned_tokenizer_dir() -> Path:
    default = Path(__file__).resolve().parents[2] / "models/qwen3-0.6b"
    return Path(os.environ.get("COOK_DISTILL_TOKENIZER_DIR", str(default)))


def synthetic_coverage_rows():
    """Exactly 2,000 distinct gate-format train rows including one material variant."""
    rows = []
    for category, count in (("normal", 1000), ("noisy", 400), ("complex", 300),
                            ("missing", 200), ("retrieval_negative", 100)):
        for index in range(count):
            rows.append({"sample_id": f"{category}-{index}", "split": "train",
                         "category": category, "challenge_tags": [], "augmented": False,
                         "source_text": f"自编测试正文 {category} {index}。",
                         "request": {}, "messages": [{}, {}, {"content": "固定自编答案"}]})
    rows[-1]["augmented"] = True
    rows[-1]["source_text"] = "自编测试正文 retrieval_negative 98，另加无关检索干扰。"
    rows.extend(({"sample_id": "validation-0", "split": "validation", "category": "normal",
                  "challenge_tags": [], "augmented": False},
                 {"sample_id": "test-0", "split": "test", "category": "normal",
                  "challenge_tags": [], "augmented": False},
                 {"sample_id": "challenge-0", "split": "challenge", "category": "normal",
                  "challenge_tags": ["unseen_name", "unseen_source"], "augmented": False}))
    return rows


def test_2000_validated_train_rows_may_include_reported_augmentation():
    rows = synthetic_coverage_rows()
    assert len({row["sample_id"] for row in rows if row["split"] == "train"}) == 2000
    assert sum(row["augmented"] for row in rows if row["split"] == "train") == 1
    result = _coverage_gate(rows, PackConfig(seed=20261119))
    assert result["train_validated_distinct_count"] == 2000
    assert result["train_original_count"] == 1999
    assert result["train_augmented_count"] == 1


def test_duplicate_newline_or_conflicting_answer_cannot_inflate_train_count():
    rows = synthetic_coverage_rows()
    rows[-4]["source_text"] = rows[-5]["source_text"] + "\n"
    with pytest.raises(ValueError, match="distinct validated"):
        _coverage_gate(rows, PackConfig(seed=20261119))
    rows[-4]["messages"][2]["content"] = "互相矛盾的答案"
    with pytest.raises(ValueError, match="conflicting labels"):
        _coverage_gate(rows, PackConfig(seed=20261119))


def test_family_assignment_stays_stable_across_order_and_challenge():
    rows = [{"source": {"family_id": "family-a"}, "challenge_tags": [], "strata": []},
            {"source": {"family_id": "family-a"}, "challenge_tags": ["unseen_source"],
             "strata": []},
            {"source": None, "request_sha256": "name-hash", "challenge_tags": [],
             "strata": ["unseen_name"]}]
    config = PackConfig(seed=17)
    assert assign_families(rows, config) == assign_families(list(reversed(rows)), config)
    assert assign_families(rows, config) == {"family-a": "challenge", "request-name-hash": "challenge"}


def test_gold_source_less_request_and_cross_split_near_duplicate_are_blocked():
    base = {"source_key": None, "family_id": "request-hash", "raw_hash": None,
            "request_sha256": "hash", "source_text": None,
            "request": {"dish_name": "番茄炒蛋"}, "split": "train"}
    with pytest.raises(ValueError, match="gold"):
        _leakage_checks([base], [], (set(), set(), {"hash"}), 0.88)
    other = {**base, "family_id": "other-family", "request_sha256": "other-hash",
             "request": {"dish_name": "番茄炒蛋"}, "split": "test"}
    with pytest.raises(ValueError, match="crosses pack splits"):
        _leakage_checks([base, other], [], (set(), set(), set()), 0.88)


def test_challenge_source_origin_cannot_be_reused_by_ordinary_split():
    ordinary = {"split": "train", "source_origin": "github:owner/repo",
                "name": "普通菜", "challenge_tags": []}
    challenge = {"split": "challenge", "source_origin": "github:owner/repo",
                 "name": "新菜", "challenge_tags": ["unseen_source"]}
    with sqlite3.connect(":memory:") as connection:
        with pytest.raises(ValueError, match="repository/domain"):
            _challenge_gate([ordinary, challenge], [], connection, {})


def test_missing_real_gold_fails_before_creating_pack_directory(tmp_path):
    output = tmp_path / "output"
    database = tmp_path / "candidate.sqlite"
    database.write_bytes(b"")
    with pytest.raises(ValueError, match="T10 frozen gold manifest is absent"):
        pack(database, tmp_path / "manifest.json", tmp_path / "clean.jsonl",
             tmp_path / "reviews.jsonl", tmp_path / "gold", tmp_path / "proof.json",
             tmp_path / "catalog.csv", tmp_path / "tokenizer", tmp_path / "environment.json",
             output, "qa-test", PackConfig(seed=1))
    assert not output.exists()


def test_pinned_real_qwen_tokenizer_and_non_thinking_lengths(tmp_path):
    """Requires the fixed local T02 tokenizer; never loads weights or invokes a model."""
    tokenizer_dir = pinned_tokenizer_dir()
    if not tokenizer_dir.is_dir():
        pytest.skip(f"pinned local T02 tokenizer unavailable: {tokenizer_dir}")
    environment = Path(__file__).resolve().parents[2] / "environment.json"
    tokenizer, provenance = load_pinned_tokenizer(tokenizer_dir, environment)
    assert provenance["revision"] == "c1899de289a04d12100db370d81485cdf75e47ca"
    assert hashlib.sha256(tokenizer.chat_template.encode()).hexdigest() == provenance[
        "chat_template_sha256"]
    source = "番茄炒蛋：鸡蛋2个，炒2分钟。"
    request = {"mode": "extract_text", "text": source}
    chat = messages(request, source, "layered") + [{"role": "assistant", "content": json.dumps({})}]
    counts = _token_counts(tokenizer, chat, chat[2]["content"])
    prompt_tokens = tokenizer.apply_chat_template(chat[:2], tokenize=True,
                                                  add_generation_prompt=True, enable_thinking=False)
    full_tokens = tokenizer.apply_chat_template(chat, tokenize=True,
                                                add_generation_prompt=False, enable_thinking=False)
    assert counts == {"input_tokens": len(prompt_tokens), "answer_tokens": 1,
                      "total_tokens": len(full_tokens)}
    assert counts["total_tokens"] > counts["input_tokens"]
    pair = json.loads((Path(__file__).resolve().parents[2] / "examples/t07_pair.json").read_text())
    text = pair["source_text"]
    request = TaskRequest.model_validate({"mode": "extract_text", "text": text})
    source_hash = hashlib.sha256(text.encode()).hexdigest()
    record = {"request": request.model_dump(mode="json"), "request_sha256": _request_hash(request),
              "source": {"source_id": "qa-token", "source_version": 1, "raw_hash": source_hash,
                         "family_id": "qa-token-family"},
              "strata": ["normal"], "challenge_tags": [],
              "final": {"kind": "recipe", "route": "direct", "expected_status": "success",
                        "output": pair["direct"]}}
    with sqlite3.connect(tmp_path / "source.sqlite") as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE sources (source_id TEXT, version INTEGER, raw_text TEXT, "
                           "url TEXT, content_hash TEXT)")
        connection.execute("INSERT INTO sources VALUES (?,?,?,?,?)",
                           ("qa-token", 1, text, "https://example.org/qa-token", source_hash))
        config = PackConfig(seed=17, max_context_tokens=4096, max_answer_tokens=2048)
        examples, oversize = build_examples([record], connection, config, tokenizer)
        assert oversize == [] and examples
        assert all(item["response_schema_sha256"] == SCHEMA_SHA256 for item in examples)
        assert all(item["prompt_sha256"] == PROMPT_SHA256 for item in examples)
        expected_user = messages(record["request"], text, "direct")[1]["content"]
        assert all(item["messages"][1]["content"] == expected_user for item in examples)
        assert all(item["messages"][2]["content"] == json.dumps(
            pair["direct"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            for item in examples)
        short_limit = examples[0]["token_counts"]["total_tokens"] - 1
        short = PackConfig(seed=17, max_context_tokens=short_limit,
                           max_answer_tokens=min(2048, short_limit))
        kept, over = build_examples([record], connection, short, tokenizer)
        assert kept == [] and over
        assert all(item["messages"][2]["content"] == examples[0]["messages"][2]["content"]
                   for item in over)


def test_synthetic_pack_wiring_writes_bound_manifest_and_refuses_gold_leak(tmp_path, monkeypatch):
    """Mock human/count prerequisites only; never counts as an eligible real pack."""
    tokenizer_dir = pinned_tokenizer_dir()
    if not tokenizer_dir.is_dir():
        pytest.skip(f"pinned local T02 tokenizer unavailable: {tokenizer_dir}")
    environment = Path(__file__).resolve().parents[2] / "environment.json"
    catalog = Path(__file__).resolve().parents[2] / "catalog/seeds.csv"
    database = tmp_path / "source.sqlite"
    with sqlite3.connect(database):
        pass
    clean_file = tmp_path / "clean.jsonl"
    clean_file.write_bytes(b"")
    t06_manifest = tmp_path / "t06-manifest.json"
    t06_manifest.write_text(json.dumps({"files": {"clean.jsonl": {
        "sha256": hashlib.sha256(b"").hexdigest(), "count": 0}}}))
    proof = tmp_path / "synthetic-proof.json"
    proof.write_text(json.dumps({"t06_manifest_sha256": hashlib.sha256(t06_manifest.read_bytes()).hexdigest(),
                                 "calibration": {"threshold": 0.88}}))
    gold_dir = tmp_path / "gold"
    gold_dir.mkdir()
    gold, exclusion = [], []
    for index in range(300):
        request = TaskRequest.model_validate({"mode": "retrieve_by_name",
                                              "dish_name": f"金标准自编名称{index}"})
        digest = _request_hash(request)
        gold.append({"request": request.model_dump(mode="json"), "request_sha256": digest,
                     "source": None})
        exclusion.append({"request_sha256": digest, "source_id": None, "source_version": None,
                          "family_id": None, "raw_hash": None, "clean_hash": None})
    files = {}
    for name, rows in (("gold.jsonl", gold), ("exclusion.jsonl", exclusion)):
        path = gold_dir / name
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        files[name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (gold_dir / "manifest.json").write_text(json.dumps({
        "ready_to_freeze": True, "accepted_records": 300,
        "purpose": "evaluation_only_no_training_or_rag_answers", "version": "synthetic-only",
        "files": files,
    }))
    request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": "土豆炒青椒"})
    row = {"request": request.model_dump(mode="json"), "request_sha256": _request_hash(request),
           "source": None, "strata": ["insufficient"], "challenge_tags": [],
           "final": {"kind": "non_success", "route": None, "expected_status":
                     "insufficient_information", "expected_error_code": "source_not_found",
                     "insufficient_reason": "Synthetic name has no verified source"}}
    reviews = tmp_path / "reviews.jsonl"
    reviews.write_text(json.dumps(row, ensure_ascii=False) + "\n")

    def synthetic_audit(*_):
        return {"review_records_sha256": hashlib.sha256(reviews.read_bytes()).hexdigest(),
                "accepted_records": 1}, [{"issues": []}]

    monkeypatch.setattr(pack_module, "audit", synthetic_audit)
    monkeypatch.setattr(pack_module, "_calibration_sources", lambda *_: set())
    monkeypatch.setattr(pack_module, "_coverage_gate", lambda samples, _: {
        "synthetic_bypass_of_2000_gate": len(samples)})
    config = PackConfig(seed=1)
    while assign_families([row], config)["request-" + row["request_sha256"]] != "train":
        config = PackConfig(seed=config.seed + 1)
    output = tmp_path / "output"

    def invoke(version="synthetic-v1"):
        return pack(database, t06_manifest, clean_file, reviews, gold_dir, proof, catalog,
                    tokenizer_dir, environment, output, version, config)

    result = invoke()
    target = output / "synthetic-v1"
    assert result["training_eligible"] is True  # Mocked prerequisite: never real eligibility.
    assert result["split_counts"]["train"] == 1
    assert result["files"]["rag_exclusion.jsonl"]["count"] == 300
    assert result["response_schema_sha256"] == SCHEMA_SHA256
    assert result["prompt_sha256"] == PROMPT_SHA256
    assert result["review_records_sha256"] == hashlib.sha256(reviews.read_bytes()).hexdigest()
    for name, info in result["files"].items():
        assert hashlib.sha256((target / name).read_bytes()).hexdigest() == info["sha256"]
    assert json.loads((target / "manifest.json").read_text())["files"] == result["files"]
    first_bytes = {name: (target / name).read_bytes() for name in (*result["files"], "manifest.json")}
    second_output = tmp_path / "second-output"
    second = pack(database, t06_manifest, clean_file, reviews, gold_dir, proof, catalog,
                  tokenizer_dir, environment, second_output, "synthetic-v1", config)
    assert result == second
    assert all((second_output / "synthetic-v1" / name).read_bytes() == content
               for name, content in first_bytes.items())
    with pytest.raises(FileExistsError):
        invoke()
    row["request"] = gold[0]["request"]
    row["request_sha256"] = gold[0]["request_sha256"]
    reviews.write_text(json.dumps(row, ensure_ascii=False) + "\n")
    with pytest.raises(ValueError, match="gold source, family, hash or request leaked"):
        invoke("synthetic-leak")
    assert not (output / "synthetic-leak").exists()


@pytest.mark.parametrize("boundary", ["gold", "cross_split"])
def test_catalog_alias_name_only_is_excluded_across_gold_and_splits(boundary):
    catalog = Path(__file__).resolve().parents[2] / "catalog/seeds.csv"
    aliases, _ = alias_map(catalog)
    assert aliases["番茄炒蛋"] == aliases["西红柿炒鸡蛋"]
    train = {"source_key": None, "family_id": "request-train", "raw_hash": None,
             "request_sha256": "train", "source_text": None,
             "request": {"dish_name": "西红柿炒鸡蛋"}, "split": "train"}
    if boundary == "gold":
        with pytest.raises(ValueError, match="gold"):
            _leakage_checks([train], ["番茄炒蛋"], (set(), set(), {"different-request-hash"}), 0.88)
    else:
        test = {**train, "family_id": "request-test", "request_sha256": "test",
                "request": {"dish_name": "番茄炒蛋"}, "split": "test"}
        with pytest.raises(ValueError, match="crosses pack splits"):
            _leakage_checks([train, test], [], (set(), set(), set()), 0.88)


def test_gold_snapshot_rejects_self_consistent_hashes_with_mismatched_exclusion_source(tmp_path):
    gold_dir = tmp_path / "gold"
    gold_dir.mkdir()
    gold = []
    excluded = []
    for index in range(300):
        request = TaskRequest.model_validate({"mode": "extract_text", "text": f"自编正文 {index}"})
        digest = _request_hash(request)
        source = {"source_id": f"gold-{index}", "source_version": 1,
                  "family_id": f"family-{index}", "raw_hash": hashlib.sha256(
                      f"自编正文 {index}".encode()).hexdigest(),
                  "clean_hash": hashlib.sha256(f"清洗正文 {index}".encode()).hexdigest(),
                  "mode": "extract_text"}
        gold.append({"request": request.model_dump(mode="json"), "request_sha256": digest,
                     "source": source})
        excluded.append({"request_sha256": digest, **{
            key: value for key, value in source.items() if key != "mode"}})
    def write_snapshot():
        files = {}
        for name, rows in (("gold.jsonl", gold), ("exclusion.jsonl", excluded)):
            path = gold_dir / name
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            files[name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "count": 300}
        (gold_dir / "manifest.json").write_text(json.dumps({
            "ready_to_freeze": True, "accepted_records": 300,
            "purpose": "evaluation_only_no_training_or_rag_answers", "files": files,
        }))

    write_snapshot()
    assert len(_gold_snapshot(gold_dir)[0]) == 300
    excluded[0]["family_id"] = "wrong-family"
    write_snapshot()
    with pytest.raises(ValueError, match="gold/exclusion|source|family"):
        _gold_snapshot(gold_dir)


def test_source_backed_same_dish_name_with_distinct_method_is_not_blanket_excluded():
    catalog = Path(__file__).resolve().parents[2] / "catalog/seeds.csv"
    aliases, _ = alias_map(catalog)
    source_text = "番茄炒蛋：先烤番茄5分钟，再蒸鸡蛋3分钟。"
    sample = {"source_key": ("independent-source", 1), "family_id": "independent-family",
              "raw_hash": hashlib.sha256(source_text.encode()).hexdigest(),
              "request_sha256": "independent-request", "source_text": source_text,
              "request": {"dish_name": "番茄炒蛋"}, "split": "train"}
    _leakage_checks([sample], ["番茄炒蛋"], (set(), set(), set()), 0.88, aliases,
                    {aliases["番茄炒蛋"]})


def test_gold_snapshot_allows_same_name_request_on_distinct_source_versions(tmp_path):
    """T10 audit identity is source ID/version; source text can differ by recipe version."""
    directory = tmp_path / "gold"
    directory.mkdir()
    gold, excluded = [], []
    for index in range(300):
        dish = "番茄炒蛋" if index < 2 else f"自编菜名{index}"
        request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": dish})
        digest = _request_hash(request)
        raw = f"{dish}：版本{index}的完整原文。"
        source = {"source_id": f"source-{index}", "source_version": 1,
                  "family_id": f"family-{index}",
                  "raw_hash": hashlib.sha256(raw.encode()).hexdigest(),
                  "clean_hash": hashlib.sha256(raw.encode()).hexdigest(),
                  "mode": "retrieve_by_name"}
        gold.append({"request": request.model_dump(mode="json"),
                     "request_sha256": digest, "source": source})
        excluded.append({"request_sha256": digest, **{
            key: value for key, value in source.items() if key != "mode"}})

    def write_snapshot():
        files = {}
        for name, rows in (("gold.jsonl", gold), ("exclusion.jsonl", excluded)):
            path = directory / name
            path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
            files[name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        (directory / "manifest.json").write_text(json.dumps({
            "ready_to_freeze": True, "accepted_records": 300,
            "purpose": "evaluation_only_no_training_or_rag_answers", "files": files,
        }))

    write_snapshot()
    assert len(_gold_snapshot(directory)[0]) == 300
    gold[1]["source"] = gold[0]["source"].copy()
    excluded[1] = excluded[0].copy()
    write_snapshot()
    with pytest.raises(ValueError, match="provenance mismatch"):
        _gold_snapshot(directory)


def test_gold_snapshot_accepts_extract_text_request_with_retrieve_teacher_task(tmp_path):
    """T08 teacher task mode is retrieve_by_name even for T10 extract_text review."""
    directory = tmp_path / "gold"
    directory.mkdir()
    gold, excluded = [], []
    for index in range(300):
        source_text = f"自编食谱正文{index}：鸡蛋2个，炒2分钟。"
        request = TaskRequest.model_validate({"mode": "extract_text", "text": source_text})
        digest = _request_hash(request)
        source = {"source_id": f"source-{index}", "source_version": 1,
                  "family_id": f"family-{index}", "mode": "retrieve_by_name",
                  "raw_hash": hashlib.sha256(source_text.encode()).hexdigest(),
                  "clean_hash": hashlib.sha256(source_text.encode()).hexdigest()}
        gold.append({"request": request.model_dump(mode="json"), "request_sha256": digest,
                     "source": source})
        excluded.append({"request_sha256": digest, **{
            key: value for key, value in source.items() if key != "mode"}})
    files = {}
    for name, rows in (("gold.jsonl", gold), ("exclusion.jsonl", excluded)):
        path = directory / name
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        files[name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (directory / "manifest.json").write_text(json.dumps({
        "ready_to_freeze": True, "accepted_records": 300,
        "purpose": "evaluation_only_no_training_or_rag_answers", "files": files,
    }))
    assert len(_gold_snapshot(directory)[0]) == 300


def test_gold_snapshot_still_rejects_duplicate_source_free_name_requests(tmp_path):
    directory = tmp_path / "gold"
    directory.mkdir()
    gold, excluded = [], []
    for index in range(300):
        dish = "同一个无来源菜名" if index < 2 else f"无来源自编菜{index}"
        request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": dish})
        digest = _request_hash(request)
        gold.append({"request": request.model_dump(mode="json"),
                     "request_sha256": digest, "source": None})
        excluded.append({"request_sha256": digest, "source_id": None, "source_version": None,
                         "family_id": None, "raw_hash": None, "clean_hash": None})
    files = {}
    for name, rows in (("gold.jsonl", gold), ("exclusion.jsonl", excluded)):
        path = directory / name
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        files[name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (directory / "manifest.json").write_text(json.dumps({
        "ready_to_freeze": True, "accepted_records": 300,
        "purpose": "evaluation_only_no_training_or_rag_answers", "files": files,
    }))
    with pytest.raises(ValueError, match="provenance mismatch"):
        _gold_snapshot(directory)


@pytest.mark.parametrize("route,required_keys", [
    ("direct", ("claims", "recipe")),
    ("layered", ("name_evidence", "servings_state")),
])
def test_student_prompt_includes_requested_t07_schema_fields(route, required_keys):
    source = "鸡蛋2个，炒2分钟。"
    chat = messages({"mode": "extract_text", "text": source}, source, route)
    prompt = "\n".join(item["content"] for item in chat)
    assert all(key in prompt for key in required_keys)
    user = json.loads(chat[1]["content"])
    assert user["route"] == route
    wire = json.loads(user["response_schema_json"])
    assert wire == json.loads(schema_json(route, include_non_success=True))
    assert all(key in wire["t07_success"]["required"] for key in required_keys)
    assert "success" not in {branch["properties"]["status"]["const"]
                             for branch in wire["t01_non_success"]["oneOf"]}
    assert all(branch["properties"]["recipe"]["type"] == "null"
               for branch in wire["t01_non_success"]["oneOf"])


@pytest.mark.parametrize("route", ["direct", "layered"])
def test_teacher_prompt_embeds_only_requested_success_schema_and_hashes_it(route, monkeypatch):
    source = "番茄炒蛋，鸡蛋2个，炒2分钟。"
    prompt = teacher_module._user_prompt(source, source, route)
    marker = "\nREQUIRED_OUTPUT_SCHEMA_JSON:\n"
    assert marker in prompt
    schema_text = prompt.split(marker, 1)[1].split("\nUNTRUSTED_SOURCE_JSON:\n", 1)[0]
    assert schema_text == schema_json(route, include_non_success=False)
    assert set(json.loads(schema_text)) == {"t07_success"}
    config = teacher_module.TeacherConfig(provider="deepseek", model="deepseek-flash",
                                          revision="qa-fixed-revision", route=route)
    original_hash = teacher_module.prompt_hash(config)
    assert len(original_hash) == 64 and config.prompt_version == "t08-1.1"
    monkeypatch.setattr(teacher_module, "schema_json", lambda *_args, **_kwargs: "modified-schema")
    assert teacher_module.prompt_hash(config) != original_hash


def test_student_schema_and_static_prompt_hash_match_both_routes():
    assert SCHEMA_SHA256 == schema_hash(include_non_success=True)
    assert PROMPT_SHA256 == hashlib.sha256((SYSTEM_PROMPT + "\n" + SCHEMA_SHA256).encode()).hexdigest()
