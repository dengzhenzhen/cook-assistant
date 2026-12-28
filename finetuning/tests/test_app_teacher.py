"""Self-authored App contract capture cases; no provider or user records."""

import copy
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from recipe_distillation.app_teacher import capture_app_text


def record() -> dict:
    source = "自编：鸡蛋2个，打散后入锅炒熟。"
    answer = {
        "name": "炒鸡蛋", "servings": 1,
        "ingredients": [{"name": "鸡蛋", "quantity": 2, "unit": "个"}],
        "tasks": [
            {"id": "beat", "recipe_id": "recipe", "name": "打蛋",
             "duration_seconds": 30, "dependencies": []},
            {"id": "fry", "recipe_id": "recipe", "name": "炒熟",
             "duration_seconds": 90, "dependencies": ["beat"],
             "resources": {"burner": 1, "wok": 1}},
        ],
    }
    return {
        "input_mode": "extract_text", "request_text": source,
        "source": {"source_id": "self-authored-1", "version": 1,
                   "origin": "self_authored", "license_basis": "self-authored test",
                   "text": source},
        "response": {"model": "deepseek-flash", "finish_reason": "stop",
                     "answer_content": json.dumps(answer, ensure_ascii=False)},
    }


def test_app_capture_preserves_raw_answer_and_teacher_graph_ids():
    item = record()
    raw = item["response"]["answer_content"]
    result = capture_app_text(item)
    assert result["status"] == "validated_recipe_draft"
    assert result["raw_answer_content"] == raw
    assert result["raw_answer_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    assert result["request_sha256"] == result["source"]["text_sha256"]
    assert result["training_projection"]["ingredients"][0]["quantity"] == "2"
    assert [task["id"] for task in result["training_projection"]["tasks"]] == ["beat", "fry"]
    assert result["training_projection"]["tasks"][1]["dependencies"] == ["beat"]
    assert "recipe_id" not in result["training_projection"]
    assert result["training_eligible"] is False
    assert result["evidence_status"] == "operator_supplied_unverified"
    assert capture_app_text(item) == result  # App UUIDs do not enter the projection.


def test_name_only_uses_app_detector_but_is_not_a_recipe_target():
    item = record()
    item["response"]["answer_content"] = '{"name_only":true,"name":"炒鸡蛋"}'
    result = capture_app_text(item)
    assert result["status"] == "name_only_requires_search"
    assert result["training_eligible"] is False


@pytest.mark.parametrize("mutation", [
    lambda item: item["response"].update(finish_reason="length"),
    lambda item: item["response"].update(answer_content='{"name":"炒鸡蛋"'),
    lambda item: item["response"].update(answer_content='{"name_only":true,"name":"菜","tasks":[]}'),
    lambda item: item["source"].update(origin="user_record"),
    lambda item: item.update(request_text="另一个来源"),
    lambda item: item["source"].update(user_id="private-id"),
])
def test_rejects_truncation_malformed_name_only_or_unlicensed_inputs(mutation):
    item = record()
    mutation(item)
    with pytest.raises(ValueError):
        capture_app_text(item)


def test_app_graph_validation_rejects_invalid_teacher_dependency():
    item = record()
    answer = json.loads(item["response"]["answer_content"])
    answer["tasks"][1]["dependencies"] = ["missing"]
    item["response"]["answer_content"] = json.dumps(answer, ensure_ascii=False)
    with pytest.raises(ValueError, match="app_recipe_validation_failed"):
        capture_app_text(item)


def test_public_source_needs_url_and_answer_duplicate_keys_are_rejected():
    item = record()
    item["source"].update(origin="public_licensed")
    with pytest.raises(ValueError, match="public_source_url_required"):
        capture_app_text(item)
    item["source"]["url"] = "https://example.org/self-authored"
    assert capture_app_text(item)["source"]["url"].startswith("https://")
    item = copy.deepcopy(item)
    item["response"]["answer_content"] = '{"name_only":true,"name":"菜","name":"另一道菜"}'
    with pytest.raises(ValueError, match="invalid_teacher_json"):
        capture_app_text(item)


def test_offline_cli_writes_once_without_provider_or_app_database(tmp_path):
    source = tmp_path / "operator-supplied.json"
    output = tmp_path / "capture.json"
    source.write_text(json.dumps(record(), ensure_ascii=False), encoding="utf-8")
    script = Path(__file__).resolve().parents[1] / "scripts/capture_app_teacher.py"
    env = {**os.environ, "PYTHONPATH": "backend:finetuning/src"}
    command = [sys.executable, str(script), "--input", str(source), "--output", str(output)]
    assert subprocess.run(command, env=env, capture_output=True, check=False).returncode == 0
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["raw_answer_content"] == record()["response"]["answer_content"]
    assert subprocess.run(command, env=env, capture_output=True, check=False).returncode != 0
    assert json.loads(output.read_text(encoding="utf-8")) == saved


@pytest.mark.parametrize("ingredients", [
    "[null]", "null", '[{"name":"盐","quantity":1e999}]',
    '[{"name":"盐","scaling":{"exponent":-1e999}}]',
    '[{"name":"盐","scaling":{"mode":[]}}]',
    '[{"name":"盐","amount":{"kind":"unknown"}}]',
])
def test_malformed_or_non_contract_ingredients_are_rejected(ingredients):
    item = record()
    answer = json.loads(item["response"]["answer_content"])
    answer["ingredients"] = "replace-me"
    item["response"]["answer_content"] = json.dumps(answer).replace('"replace-me"', ingredients)
    with pytest.raises(ValueError):
        capture_app_text(item)


def test_capture_canonicalizes_model_recipe_ids_without_changing_references():
    item = record()
    answer = json.loads(item["response"]["answer_content"])
    answer["tasks"][0]["recipe_id"] = {"arbitrary": "provider value"}
    answer["tasks"][1]["recipe_id"] = "unrelated"
    item["response"]["answer_content"] = json.dumps(answer, ensure_ascii=False)
    captured = capture_app_text(item)
    tasks = captured["training_projection"]["tasks"]
    assert [task["recipe_id"] for task in tasks] == ["recipe", "recipe"]
    assert tasks[1]["dependencies"] == [tasks[0]["id"]]
    assert captured["raw_answer_content"] == item["response"]["answer_content"]


def test_identical_duplicates_canonicalize_without_changing_raw_reply():
    item = record()
    raw = item["response"]["answer_content"].replace(
        '"unit": "个"',
        '"unit": "个", "role": "main", "role": "main", '
        '"scaling": {"mode":"auto","exponent":0.8}, "scaling": {"exponent":0.80,"mode":"auto"}',
    )
    item["response"]["answer_content"] = raw
    result = capture_app_text(item)
    assert result["raw_answer_content"].encode() == raw.encode()
    assert result["raw_answer_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    assert result["training_projection"]["ingredients"][0]["role"] == "main"
    assert result["training_projection"]["ingredients"][0]["scaling"] == {
        "mode": "auto", "exponent": 0.8,
    }


@pytest.mark.parametrize(("left", "right"), [
    ("true", "1"),
    ('{"value":[true]}', '{"value":[1]}'),
    ("1", "1.0"),
    ("0.0", "-0.0"),
    ("1.00000000000000001", "1.0"),
    ("[1,2]", "[2,1]"),
])
def test_duplicate_values_reject_type_precision_or_order_mismatch(left, right):
    item = record()
    item["response"]["answer_content"] = (
        '{"name_only":true,"name":"炒鸡蛋","duplicate":' + left + ',"duplicate":' + right + '}'
    )
    with pytest.raises(ValueError, match="invalid_teacher_json"):
        capture_app_text(item)


@pytest.mark.parametrize("size", [1, 80, 81])
def test_name_only_input_uses_app_length_limit(size):
    item = record()
    name = "菜" * size
    item.update(input_mode="retrieve_by_name", request_text=name)
    item["source"]["text"] = name
    item["response"]["answer_content"] = json.dumps({"name_only": True, "name": name})
    if size == 81:
        with pytest.raises(ValueError, match="80 characters"):
            capture_app_text(item)
    else:
        result = capture_app_text(item)
        assert result["input_mode"] == "retrieve_by_name"
        assert result["status"] == "name_only_requires_search"


def test_name_only_input_rejects_uncorrelated_name_or_full_recipe():
    item = record()
    item.update(input_mode="retrieve_by_name", request_text="炒鸡蛋")
    item["source"]["text"] = "炒鸡蛋"
    with pytest.raises(ValueError, match="name_request_requires_name_only_answer"):
        capture_app_text(item)
    item["response"]["answer_content"] = '{"name_only":true,"name":"蛋炒饭"}'
    with pytest.raises(ValueError, match="name_only_answer_differs_from_request"):
        capture_app_text(item)
