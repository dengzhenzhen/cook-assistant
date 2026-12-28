import copy
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from recipe_distillation.contract import TaskRequest
from recipe_distillation.data_store import DataStore
from recipe_distillation.gold_review import _request_hash
from recipe_distillation.response_schema import schema_json
from recipe_distillation.split_pack import (
    PackConfig,
    _challenge_gate,
    _coverage_gate,
    _gold_snapshot,
    _leakage_checks,
    alias_map,
    assign_families,
    build_examples,
    normalized_name,
    pack,
    source_origin,
)
from recipe_distillation.training_protocol import expected_answer, messages, validate_answer

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())


class FakeTokenizer:
    def apply_chat_template(self, chat, **_):
        return list("".join(item["content"] for item in chat).encode())

    def encode(self, text, **_):
        return list(text.encode())


def record(source_id="fixture", family="family", text=None, tags=None, strata=None):
    text = text or PAIR["source_text"]
    request = TaskRequest.model_validate({"mode": "extract_text", "text": text})
    return {"request": request.model_dump(mode="json"),
            "request_sha256": _request_hash(request),
            "source": {"source_id": source_id, "source_version": 1,
                       "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
                       "clean_hash": hashlib.sha256(text.encode()).hexdigest(),
                       "family_id": family},
            "strata": strata or ["normal"], "challenge_tags": tags or [],
            "final": {"kind": "recipe", "route": "direct", "expected_status": "success",
                      "output": copy.deepcopy(PAIR["direct"])}}


def test_response_protocol_distinguishes_t07_recipe_and_t01_rejection():
    item = record()
    positive = expected_answer(item["final"])
    assert validate_answer(PAIR["source_text"], "direct", positive) == "recipe"
    chat = messages(item["request"], PAIR["source_text"], "direct")
    user = json.loads(chat[1]["content"])
    assert user["source_text"] == PAIR["source_text"] and user["mode"] == "extract_text"
    wire = json.loads(user["response_schema_json"])
    assert "claims" in wire["t07_success"]["properties"]
    assert wire["t01_non_success"]["oneOf"][0]["properties"]["recipe"] == {"type": "null"}
    assert "response_schema_json" in chat[1]["content"]
    assert schema_json("direct", include_non_success=True) != schema_json(
        "layered", include_non_success=True)
    negative = expected_answer({"kind": "non_success", "expected_status": "needs_human_review",
                                "expected_error_code": "multiple_recipes",
                                "insufficient_reason": "two recipes in one source"})
    assert negative["recipe"] is None
    assert validate_answer(None, "layered", negative) == "non_success"
    with pytest.raises(ValueError, match="success must use T07"):
        validate_answer(PAIR["source_text"], "direct", {"contract_version": "1.0",
            "status": "success", "recipe": PAIR["expected_recipe"]})


def test_config_cannot_reduce_train_or_use_nonfinite_ratios():
    with pytest.raises(ValueError):
        PackConfig(seed=1, min_train_samples=1999)
    with pytest.raises(ValueError):
        PackConfig(seed=1, train_fraction=float("nan"))


def test_family_is_assigned_once_before_challenge_override():
    config = PackConfig(seed=7)
    one = record(source_id="a", family="shared")
    two = record(source_id="b", family="shared", tags=["unseen_name"])
    assignment = assign_families([one, two], config)
    assert assignment == {"shared": "challenge"}
    assert assign_families([two, one], config) == assignment


def test_origin_and_alias_holdouts_are_repository_and_name_aware(tmp_path):
    assert source_origin("https://github.com/Anduin2017/HowToCook/blob/a/one.md") == (
        source_origin("https://raw.githubusercontent.com/Anduin2017/HowToCook/a/two.md"))
    assert source_origin("https://example.org/a") == source_origin("https://example.org/b")
    assert normalized_name(" 番茄 炒蛋！") == "番茄炒蛋"
    catalog = Path(__file__).resolve().parents[1] / "catalog/seeds.csv"
    aliases, digest = alias_map(catalog)
    assert len(digest) == 64
    assert aliases["西红柿炒鸡蛋"] == aliases["番茄炒蛋"]
    ordinary = {"split": "train", "source_origin": "github:anduin2017/howtocook",
                "name": "番茄炒蛋", "challenge_tags": []}
    challenge = {"split": "challenge", "source_origin": "github:anduin2017/howtocook",
                 "name": "西红柿炒鸡蛋", "challenge_tags": ["unseen_name", "unseen_source"]}
    with sqlite3.connect(":memory:") as conn:
        with pytest.raises(ValueError, match="name or alias"):
            _challenge_gate([ordinary, challenge], [], conn, aliases)
    challenge["name"] = "新菜"
    with sqlite3.connect(":memory:") as conn:
        with pytest.raises(ValueError, match="repository/domain"):
            _challenge_gate([ordinary, challenge], [], conn, aliases)
    challenge["source_origin"] = None
    with sqlite3.connect(":memory:") as conn:
        with pytest.raises(ValueError, match="lacks a real name or source"):
            _challenge_gate([ordinary, challenge], [], conn, aliases)


def test_augmented_copy_format_revalidates_and_keeps_family(tmp_path):
    text = PAIR["source_text"]
    db = sqlite3.connect(tmp_path / "source.sqlite")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE sources (source_id TEXT,version INTEGER,raw_text TEXT,url TEXT,content_hash TEXT)")
    db.execute("INSERT INTO sources VALUES (?,?,?,?,?)",
               ("fixture", 1, text, "https://example.org/recipe", hashlib.sha256(text.encode()).hexdigest()))
    item = record()
    config = PackConfig(seed=7, max_context_tokens=100000, max_answer_tokens=50000)
    while assign_families([item], config)["family"] != "train":
        config = PackConfig(seed=config.seed + 1,
                            max_context_tokens=100000, max_answer_tokens=50000)
    examples, oversize = build_examples([item], db, config, FakeTokenizer())
    assert oversize == [] and len(examples) == 2
    assert {entry["augmented"] for entry in examples} == {True, False}
    assert {entry["family_id"] for entry in examples} == {"family"}
    assert all(entry["response_kind"] == "recipe" for entry in examples)
    assert any(entry["source_text"].endswith("\n") for entry in examples)
    again, _ = build_examples([item], db, config, FakeTokenizer())
    assert examples == again
    short = PackConfig(seed=config.seed, max_context_tokens=100, max_answer_tokens=50)
    kept, oversized = build_examples([item], db, short, FakeTokenizer())
    assert kept == [] and len(oversized) == 2
    assert all(entry["messages"][2]["content"] == examples[0]["messages"][2]["content"]
               for entry in oversized)
    db.close()


def test_leakage_catches_gold_and_cross_split_near_duplicates():
    sample = {"source_key": ("a", 1), "family_id": "family-a", "raw_hash": "hash-a",
              "request_sha256": "request-a", "source_text": PAIR["source_text"],
              "request": {}, "split": "train"}
    with pytest.raises(ValueError, match="gold"):
        _leakage_checks([sample], [], (set(), {"family-a"}, set()), 0.88)
    with pytest.raises(ValueError, match="near-duplicate gold"):
        _leakage_checks([sample], [PAIR["source_text"] + "!"], (set(), set(), set()), 0.88)
    other = {**sample, "source_key": ("b", 1), "family_id": "family-b", "split": "test",
             "source_text": PAIR["source_text"] + "!"}
    with pytest.raises(ValueError, match="crosses pack splits"):
        _leakage_checks([sample, other], [], (set(), set(), set()), 0.88)


def test_coverage_requires_two_thousand_and_target_mix():
    config = PackConfig(seed=1)
    samples = []
    for category, count in (("normal", 1000), ("noisy", 400), ("complex", 300),
                            ("missing", 200), ("retrieval_negative", 100)):
        for _ in range(count):
            samples.append({"split": "train", "category": category, "challenge_tags": [],
                            "source_text": f"distinct recipe body {len(samples)}",
                            "request": {}, "messages": [{}, {}, {"content": "valid answer"}],
                            "augmented": False})
    samples.extend([{"split": "validation", "category": "normal", "challenge_tags": []},
                    {"split": "test", "category": "normal", "challenge_tags": []},
                    {"split": "challenge", "category": "normal",
                     "challenge_tags": ["unseen_name", "unseen_source"]}])
    assert _coverage_gate(samples, config)["train_category_counts"]["normal"] == 1000
    samples.pop(0)
    with pytest.raises(ValueError, match="at least 2000"):
        _coverage_gate(samples, config)
    duplicate = {**samples[0], "source_text": samples[0]["source_text"] + "\n", "augmented": True}
    samples.append(duplicate)
    with pytest.raises(ValueError, match="distinct validated"):
        _coverage_gate(samples, config)
    samples[-1] = {**duplicate, "source_text": "new independently validated noise body"}
    assert _coverage_gate(samples, config)["train_validated_distinct_count"] == 2000
    assert _coverage_gate(samples, config)["train_augmented_count"] == 1


def test_missing_gold_snapshot_fails_before_pack_output(tmp_path):
    with pytest.raises(ValueError, match="gold manifest is absent"):
        _gold_snapshot(tmp_path / "missing")


def test_pack_path_retains_name_only_request_for_leakage_and_coverage(tmp_path, monkeypatch):
    import recipe_distillation.split_pack as module

    request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": "无来源自编菜"})
    item = {"request": request.model_dump(mode="json"), "request_sha256": _request_hash(request),
            "source": None, "strata": ["insufficient"], "challenge_tags": [],
            "final": {"kind": "non_success", "route": None,
                      "expected_status": "insufficient_information",
                      "expected_error_code": "source_not_found", "insufficient_reason": "无可靠来源"}}
    database = tmp_path / "source.sqlite"
    store = DataStore(database)
    store.close()
    reviews = tmp_path / "reviews.jsonl"
    reviews.write_text(json.dumps(item, ensure_ascii=False) + "\n", encoding="utf-8")
    clean = tmp_path / "clean.jsonl"
    clean.write_text("", encoding="utf-8")
    t06 = tmp_path / "t06.json"
    t06.write_text(json.dumps({"files": {"clean.jsonl": {"sha256": hashlib.sha256(b"").hexdigest()}}}))
    proof = tmp_path / "proof.json"
    proof.write_text(json.dumps({"t06_manifest_sha256": hashlib.sha256(t06.read_bytes()).hexdigest(),
                                 "calibration": {"threshold": 0.88}}))
    gold_request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": "另一自编菜"})
    gold = {"request": gold_request.model_dump(mode="json"),
            "request_sha256": _request_hash(gold_request), "source": None,
            "strata": ["insufficient"], "challenge_tags": [], "final": item["final"]}
    excluded = {"request_sha256": gold["request_sha256"], "source_id": None,
                "source_version": None, "family_id": None, "raw_hash": None}
    monkeypatch.setattr(module, "_gold_snapshot", lambda _: ([gold], [excluded],
                           {"version": "fixture"}, "gold-manifest-hash"))
    monkeypatch.setattr(module, "_calibration_sources", lambda *_: set())
    monkeypatch.setattr(module, "audit", lambda *_: (
        {"review_records_sha256": hashlib.sha256(reviews.read_bytes()).hexdigest(),
         "accepted_records": 1}, [{"issues": []}]))
    monkeypatch.setattr(module, "load_pinned_tokenizer", lambda *_: (FakeTokenizer(), {"fixture": True}))
    monkeypatch.setattr(module, "_coverage_gate", lambda samples, *_: {
        "fixture_bypassed_count_gate": len(samples)})
    output = tmp_path / "packed"
    manifest = pack(database, t06, clean, reviews, tmp_path / "gold", proof,
                    Path(__file__).resolve().parents[1] / "catalog/seeds.csv",
                    tmp_path / "tokenizer", tmp_path / "environment.json", output,
                    "self-authored", PackConfig(seed=1, max_context_tokens=100000,
                                                max_answer_tokens=50000))
    assert manifest["name_only_input_count"] == 1
    rows = [json.loads(line) for split in ("train", "validation", "test", "challenge")
            for line in (output / "self-authored" / f"{split}.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["request"]["dish_name"] == "无来源自编菜"


def test_source_free_aliases_share_family_and_cannot_cross_gold_or_splits():
    catalog = Path(__file__).resolve().parents[1] / "catalog/seeds.csv"
    aliases, _ = alias_map(catalog)

    def name_record(name):
        request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": name})
        return {"request": request.model_dump(mode="json"), "request_sha256": _request_hash(request),
                "source": None, "strata": ["insufficient"], "challenge_tags": [],
                "final": {"kind": "non_success", "route": None,
                          "expected_status": "insufficient_information",
                          "expected_error_code": "source_not_found", "insufficient_reason": "无来源"}}

    first, second = name_record("番茄炒蛋"), name_record("西红柿炒鸡蛋")
    with sqlite3.connect(":memory:") as connection:
        config = PackConfig(seed=7, max_context_tokens=100000, max_answer_tokens=50000)
        samples, oversize = build_examples([first, second], connection, config,
                                           FakeTokenizer(), aliases)
    assert oversize == []
    assert samples[0]["family_id"] == samples[1]["family_id"]
    assert samples[0]["split"] == samples[1]["split"]
    with pytest.raises(ValueError, match="gold source-free dish name or alias"):
        _leakage_checks(samples, [], (set(), set(), set()), 0.88, aliases,
                        {aliases[normalized_name("番茄炒蛋")]})
    samples[1]["split"] = "test" if samples[0]["split"] != "test" else "train"
    with pytest.raises(ValueError, match="crosses pack splits"):
        _leakage_checks(samples, [], (set(), set(), set()), 0.88, aliases)


def test_frozen_gold_exclusion_binds_canonical_request_and_source_fields(tmp_path):
    directory = tmp_path / "gold"
    directory.mkdir()
    gold, excluded = [], []
    for index in range(300):
        request = TaskRequest.model_validate({"mode": "retrieve_by_name",
                                              "dish_name": f"自编冻结菜{index}"})
        digest = _request_hash(request)
        gold.append({"request": request.model_dump(mode="json"),
                     "request_sha256": digest, "source": None})
        excluded.append({"request_sha256": digest, "source_id": None,
                         "source_version": None, "family_id": None,
                         "raw_hash": None, "clean_hash": None})

    def write_snapshot():
        files = {}
        for name, rows in (("gold.jsonl", gold), ("exclusion.jsonl", excluded)):
            path = directory / name
            path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
            files[name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        (directory / "manifest.json").write_text(json.dumps({
            "ready_to_freeze": True, "accepted_records": 300,
            "purpose": "evaluation_only_no_training_or_rag_answers", "files": files}))

    write_snapshot()
    assert len(_gold_snapshot(directory)[0]) == 300
    excluded[0]["family_id"] = "forged-family"
    write_snapshot()
    with pytest.raises(ValueError, match="provenance mismatch"):
        _gold_snapshot(directory)
    excluded[0]["family_id"] = None
    gold[0]["request"]["dish_name"] = "篡改菜名"
    write_snapshot()
    with pytest.raises(ValueError, match="provenance mismatch"):
        _gold_snapshot(directory)


def test_gold_distinguishes_same_query_with_two_full_sources(tmp_path):
    directory = tmp_path / "gold"
    directory.mkdir()
    gold, excluded = [], []
    request = TaskRequest.model_validate({"mode": "retrieve_by_name", "dish_name": "同名异做法"})
    digest = _request_hash(request)
    for index in range(300):
        source = {"source_id": f"source-{index}", "source_version": 1,
                  "family_id": f"family-{index}", "mode": "extract_text",
                  "raw_hash": hashlib.sha256(f"raw-{index}".encode()).hexdigest(),
                  "clean_hash": hashlib.sha256(f"clean-{index}".encode()).hexdigest()}
        gold.append({"request": request.model_dump(mode="json"),
                     "request_sha256": digest, "source": source})
        excluded.append({"request_sha256": digest,
                         **{key: value for key, value in source.items() if key != "mode"}})

    def write():
        files = {}
        for name, rows in (("gold.jsonl", gold), ("exclusion.jsonl", excluded)):
            path = directory / name
            path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
            files[name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        (directory / "manifest.json").write_text(json.dumps({
            "ready_to_freeze": True, "accepted_records": 300,
            "purpose": "evaluation_only_no_training_or_rag_answers", "files": files}))

    write()
    assert len(_gold_snapshot(directory)[0]) == 300  # Source task mode and request mode differ legally.
    gold[1]["source"] = gold[0]["source"].copy()
    excluded[1].update({key: value for key, value in gold[0]["source"].items()
                        if key != "mode"})
    write()
    with pytest.raises(ValueError, match="provenance mismatch"):
        _gold_snapshot(directory)
