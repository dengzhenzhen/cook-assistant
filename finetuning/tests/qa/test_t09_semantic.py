"""Independent T09 semantic and queue checks using self-authored candidates."""

import copy
import hashlib
import importlib.util
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cook_scheduler.engine import generate_plan
from cook_scheduler.models import ContinuousGroup, Request, Task

from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.output_contract import (
    DirectOutput,
    LayeredOutput,
    convert_direct,
    convert_layered,
)
from recipe_distillation.semantic_validation import validate_candidate

ROOT = Path(__file__).resolve().parents[3]
PAIR = json.loads((ROOT / "finetuning/examples/t07_pair.json").read_text())


def candidate(route="direct"):
    raw = PAIR["source_text"]
    output = copy.deepcopy(PAIR[route])
    parsed = DirectOutput.model_validate(output) if route == "direct" else LayeredOutput.model_validate(output)
    recipe = convert_direct(raw, parsed) if route == "direct" else convert_layered(raw, parsed)
    return {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
            "training_eligible": False, "route": route,
            "source_id": "self-authored", "source_version": 1,
            "raw_hash": hashlib.sha256(raw.encode()).hexdigest(),
            "clean_hash": hashlib.sha256(raw.encode()).hexdigest(),
            "output": output, "converted_recipe": recipe.model_dump(mode="json")}


def queue_module():
    path = ROOT / "finetuning/scripts/validate_candidates.py"
    spec = importlib.util.spec_from_file_location("t09_queue_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def populated_store(tmp_path, labels, *, preserve_metadata=False):
    database = tmp_path / "candidates.sqlite"
    store = DataStore(database)
    for index, label in enumerate(labels):
        source_id = f"self-authored-{index}"
        source = SourceInput(
            source_id=source_id, family_id=source_id,
            url=f"https://example.org/{source_id}",
            fetched_at=datetime.now(timezone.utc),
            license_basis="self-authored QA fixture", raw_text=PAIR["source_text"],
        )
        version, _ = store.import_source(source)
        task = store.create_task(source_id, version, TaskMode.RETRIEVE_BY_NAME, f"t08-qa-{index}")
        assert store.claim_stage(task, "clean")
        store.complete_stage(task, "clean", {"text": PAIR["source_text"]})
        assert store.claim_stage(task, "labeled")
        label = copy.deepcopy(label)
        if not preserve_metadata:
            label["source_id"] = source_id
        store.complete_stage(task, "labeled", {
            "label": label, "teacher_model": "self-authored", "prompt_version": "t08-1.0",
            "evidence": [], "estimated_fields": [],
        })
    store.close()
    return database


@pytest.mark.parametrize("route", ["direct", "layered"])
def test_valid_t07_routes_remain_pending_review(route):
    result = validate_candidate(PAIR["source_text"], candidate(route))
    assert result["status"] in {"semantic_pass", "review_required"}
    assert result["destination"] == "human_review"
    assert result["training_eligible"] is False
    assert result["feasibility"] == "feasible"


def test_wrong_candidate_source_id_and_version_are_quarantined(tmp_path):
    label = candidate()
    label["source_id"] = "another-source"
    label["source_version"] = 999
    database = populated_store(tmp_path, [label], preserve_metadata=True)
    report = queue_module().run(database, tmp_path / "queues", "qa-v1")
    rows = [json.loads(line) for line in (
        tmp_path / "queues/qa-v1/quarantine.jsonl"
    ).read_text().splitlines()]
    assert report["candidate_count"] == len(rows) == 1
    assert rows[0]["status"] == "label_invalid"
    assert rows[0]["destination"] == "quarantine"
    assert any(issue["code"] == "candidate_source_mismatch" for issue in rows[0]["issues"])


def test_queue_is_versioned_read_only_and_retains_source_identity(tmp_path):
    database = populated_store(tmp_path, [candidate()])
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    run = queue_module().run
    report = run(database, tmp_path / "queues", "qa-v1")
    records = [json.loads(line) for line in (
        tmp_path / "queues/qa-v1/decisions.jsonl"
    ).read_text().splitlines()]
    assert report["candidate_count"] == len(records) == 1
    assert report["training_eligible"] is False
    assert report["false_rejections"] == "NOT_MEASURED_REQUIRES_HUMAN_REVIEW"
    assert records[0]["source_id"] == "self-authored-0"
    assert records[0]["source_version"] == 1
    assert records[0]["destination"] == "human_review"
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before
    with pytest.raises(FileExistsError):
        run(database, tmp_path / "queues", "qa-v1")
    assert run(database, tmp_path / "queues", "qa-v2") == report | {"version": "qa-v2"}


def test_unknown_candidate_version_appears_in_quarantine(tmp_path):
    invalid = candidate()
    invalid["candidate_version"] = "unknown-version"
    database = populated_store(tmp_path, [invalid])
    report = queue_module().run(database, tmp_path / "queues", "qa-v1")
    rows = [json.loads(line) for line in (
        tmp_path / "queues/qa-v1/quarantine.jsonl"
    ).read_text().splitlines()]
    assert report["candidate_count"] == len(rows) == 1
    assert rows[0]["status"] == "label_invalid"
    assert rows[0]["issues"][0]["code"] == "candidate_version_unsupported"


def test_invalid_source_hash_is_quarantined_with_stable_error_code(tmp_path):
    invalid = candidate()
    invalid["raw_hash"] = "0" * 64
    database = populated_store(tmp_path, [invalid])
    run = queue_module().run
    first = run(database, tmp_path / "queues", "qa-v1")
    second = run(database, tmp_path / "queues", "qa-v2")
    rows = [json.loads(line) for line in (
        tmp_path / "queues/qa-v1/quarantine.jsonl"
    ).read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["status"] == "label_invalid"
    assert rows[0]["destination"] == "quarantine"
    assert rows[0]["feasibility"] == "not_checked"
    assert rows[0]["issues"] == [{"code": "candidate_source_mismatch",
                                  "field_path": "candidate", "evidence": []}]
    assert first["error_code_counts"] == second["error_code_counts"] == {
        "candidate_source_mismatch": 1,
    }
    assert (tmp_path / "queues/qa-v1/quarantine.jsonl").read_bytes() == (
        tmp_path / "queues/qa-v2/quarantine.jsonl"
    ).read_bytes()


@pytest.mark.parametrize("field,value", [
    ("source_id", "other"), ("source_version", 2),
    ("raw_hash", "0" * 64), ("clean_hash", "0" * 64),
])
def test_each_source_binding_mismatch_is_quarantined(tmp_path, field, value):
    label = candidate()
    label["source_id"] = "self-authored-0"
    label[field] = value
    database = populated_store(tmp_path, [label], preserve_metadata=True)
    report = queue_module().run(database, tmp_path / "queues", "qa-v1")
    row = json.loads((tmp_path / "queues/qa-v1/quarantine.jsonl").read_text().strip())
    assert report["candidate_count"] == 1
    assert row["status"] == "label_invalid"
    assert row["issues"][0]["code"] == "candidate_source_mismatch"


def test_malformed_labeled_payload_is_counted_and_quarantined(tmp_path):
    database = populated_store(tmp_path, [candidate()])
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE stages SET payload_json=? WHERE layer='labeled' AND status='succeeded'",
            (json.dumps({"label": "malformed"}),),
        )
    report = queue_module().run(database, tmp_path / "queues", "qa-v1")
    row = json.loads((tmp_path / "queues/qa-v1/quarantine.jsonl").read_text().strip())
    assert report["candidate_count"] == 1
    assert row["issues"][0]["code"] == "candidate_format_invalid"
    assert row["destination"] == "quarantine"


def test_two_preparations_overlap_and_both_finish_before_hot_group():
    tasks = [
        Task(id="soak", recipe_id="dish", name="泡发香菇", duration_seconds=90,
             attention_type="passive"),
        Task(id="cut", recipe_id="dish", name="切鸡块", duration_seconds=60),
        Task(id="heat", recipe_id="dish", name="热锅", duration_seconds=30),
        Task(id="fry", recipe_id="dish", name="翻炒", duration_seconds=40,
             dependencies=["soak", "cut"]),
    ]
    plan = generate_plan(Request(
        tasks=tasks, capacities={}, cook_count=2,
        continuous_groups=[ContinuousGroup(task_ids=["heat", "fry"])],
    ), time_limit_seconds=2)
    by_id = {row.task_id: row for row in plan.tasks}
    assert by_id["soak"].start_seconds < by_id["cut"].end_seconds
    assert by_id["cut"].start_seconds < by_id["soak"].end_seconds
    assert by_id["heat"].start_seconds >= max(
        by_id["soak"].end_seconds, by_id["cut"].end_seconds,
    )
    assert by_id["fry"].start_seconds == by_id["heat"].end_seconds


def test_external_dependency_lift_that_forms_cycle_is_rejected():
    tasks = [
        Task(id="heat", recipe_id="dish", name="热锅", duration_seconds=10),
        Task(id="prep", recipe_id="dish", name="备料", duration_seconds=10,
             dependencies=["heat"]),
        Task(id="finish", recipe_id="dish", name="收汁", duration_seconds=10,
             dependencies=["prep"]),
    ]
    with pytest.raises(ValueError, match="cyclic task dependencies"):
        Request(tasks=tasks, capacities={}, cook_count=2,
                continuous_groups=[ContinuousGroup(task_ids=["heat", "finish"])])
