"""Synthetic T06 proof fixtures for the T08 live calibration gate; no model calls."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

import recipe_distillation.teacher as teacher_module
from recipe_distillation.collection import CallBudget
from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.teacher import TeacherClient, TeacherConfig, TeacherPipeline


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))


def synthetic_proof(tmp_path: Path, monkeypatch):
    """Build a self-authored, internally consistent artifact; never claim human review."""
    monkeypatch.setattr(teacher_module, "__file__", str(
        tmp_path / "src/recipe_distillation/teacher.py",
    ))
    run = tmp_path / "run"
    run.mkdir()
    provenance_dir = tmp_path / "provenance"
    provenance_dir.mkdir()
    store = DataStore(tmp_path / "sources.sqlite")
    clean_rows = []
    tasks = []
    for index in range(15):
        source_id = f"self-authored-{index:02d}"
        text = f"# 自编菜谱{index}\n## 食材\n- 鸡蛋{index + 1}个\n## 步骤\n1. 切菜。\n2. 放入锅中煮熟。"
        source = SourceInput(
            source_id=source_id, family_id=source_id,
            url=f"https://example.org/{source_id}",
            fetched_at=datetime.now(timezone.utc),
            license_basis="self-authored synthetic calibration fixture", raw_text=text,
        )
        version, _ = store.import_source(source)
        task = store.create_task(source_id, version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
        assert store.claim_stage(task, "clean")
        store.complete_stage(task, "clean", {"text": text})
        clean_rows.append({"task_id": task, "source_id": source_id, "source_version": version,
                           "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
                           "clean_hash": hashlib.sha256(text.encode()).hexdigest(),
                           "clean_text": text})
        tasks.append((task, source_id, version))
    queue = []
    for left_index in range(15):
        for right_index in range(left_index + 1, 15):
            left, left_id, left_version = tasks[left_index]
            right, right_id, right_version = tasks[right_index]
            queue.append({"left": left, "right": right,
                          "left_source_id": left_id, "right_source_id": right_id,
                          "left_version": left_version, "right_version": right_version,
                          "similarity": 0.1, "exact": False})
    queue = queue[:100]
    # A valid signoff needs reviewed examples from both truth classes.
    queue[0]["similarity"] = 0.9
    decisions = [{**row, "human_label": "same" if index == 0 else "different",
                  "human_reviewed": True,
                  "reviewer_id": "synthetic-only", "reviewed_at": "2026-11-18T12:00:00Z"}
                 for index, row in enumerate(queue)]
    clean_path = run / "clean.jsonl"
    queue_path = run / "review_pairs.jsonl"
    decisions_path = run / "decisions.jsonl"
    write_jsonl(clean_path, clean_rows)
    write_jsonl(queue_path, queue)
    write_jsonl(decisions_path, decisions)
    manifest = {"version": "self-authored-qa", "clean_version": "t06-1.0",
                "files": {"clean.jsonl": {"count": len(clean_rows), "sha256": digest(clean_path)},
                          "review_pairs.jsonl": {"count": len(queue),
                                                 "sha256": digest(queue_path)}}}
    manifest_path = run / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    provenance_path = provenance_dir / "synthetic-t06.json"
    provenance_path.write_text(json.dumps({**manifest, "input_commit": "synthetic-qa",
                                           "input_dataset_sha256": "synthetic-qa"}))
    proof = {"format_version": "t06-human-calibration-1",
             "t06_manifest_path": "run/manifest.json",
             "t06_provenance_path": "provenance/synthetic-t06.json",
             "review_pairs_path": "run/review_pairs.jsonl",
             "clean_file_path": "run/clean.jsonl",
             "decisions_file_path": "run/decisions.jsonl",
             "t06_manifest_sha256": digest(manifest_path), "clean_version": "t06-1.0",
             "calibration": {"threshold": 0.88, "decision_sha256": digest(decisions_path),
                             "reviewed_pair_count": 100, "false_merge_count": 0,
                             "missed_merge_count": 0, "reviewer_ids": ["synthetic-only"],
                             "signed_off_by": "synthetic-only",
                             "signed_off_at": "2026-11-18T12:00:00Z",
                             "signoff_statement": "QA synthetic fixture only"}}
    proof_path = tmp_path / "synthetic-proof.json"
    proof_path.write_text(json.dumps(proof))
    return store, proof_path, proof, clean_path, queue_path, decisions_path


class NoNetworkTransport(httpx.BaseTransport):
    def handle_request(self, request):
        raise AssertionError("calibration tests must not make model requests")


def construct_live_local(store: DataStore, proof_path: Path):
    client = TeacherClient(TeacherConfig("local", "self-authored-fixture", "qa", "direct"),
                           NoNetworkTransport())
    try:
        return TeacherPipeline(store, client, CallBudget(1, 1, allow_paid=True,
                                                         price_per_call_usd=0), proof_path)
    finally:
        client.close()


def test_synthetic_proof_exercises_positive_gate_without_model_call(tmp_path: Path, monkeypatch):
    store, proof_path, _, _, _, _ = synthetic_proof(tmp_path, monkeypatch)
    try:
        pipeline = construct_live_local(store, proof_path)
        assert len(pipeline.calibrated_sources) == 15
        assert store.connection.execute("SELECT count(*) FROM teacher_attempts").fetchone()[0] == 0
    finally:
        store.close()


@pytest.mark.parametrize("label", ["same", "different"])
def test_single_class_review_cannot_sign_off(tmp_path: Path, monkeypatch, label):
    store, proof_path, proof, _, _, decisions_path = synthetic_proof(tmp_path, monkeypatch)
    decisions = [json.loads(line) for line in decisions_path.read_text().splitlines()]
    for decision in decisions:
        decision["human_label"] = label
    write_jsonl(decisions_path, decisions)
    proof["calibration"]["decision_sha256"] = digest(decisions_path)
    proof["calibration"]["false_merge_count"] = 1 if label == "different" else 0
    proof["calibration"]["missed_merge_count"] = 99 if label == "same" else 0
    proof_path.write_text(json.dumps(proof))
    try:
        with pytest.raises(ValueError, match="calibration proof"):
            construct_live_local(store, proof_path)
        assert store.connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE name='teacher_attempts'",
        ).fetchone()[0] == 0
    finally:
        store.close()


def test_current_clean_stage_must_match_calibrated_hash(tmp_path: Path, monkeypatch):
    store, proof_path, _, _, _, _ = synthetic_proof(tmp_path, monkeypatch)
    try:
        pipeline = construct_live_local(store, proof_path)
        with store.connection:
            store.connection.execute(
                "UPDATE stages SET payload_json=? WHERE layer='clean' AND task_id=("
                "SELECT task_id FROM tasks WHERE source_id='self-authored-00' "
                "AND pipeline_version='t05-import-1.0')",
                (json.dumps({"text": "uncalibrated clean text"}),),
            )
        with pytest.raises(ValueError, match="absent from calibrated"):
            pipeline.run("self-authored-00")
        assert store.connection.execute("SELECT count(*) FROM teacher_attempts").fetchone()[0] == 0
    finally:
        store.close()


@pytest.mark.parametrize("damage", [
    "missing_decision", "duplicate_decision", "wrong_source_version", "unsupported_label",
    "not_reviewed", "missing_reviewer", "missing_signoff", "wrong_decision_hash",
    "wrong_clean_hash", "wrong_queue_hash", "wrong_manifest_hash", "false_count",
])
def test_incomplete_or_tampered_synthetic_proof_rejected(tmp_path: Path, monkeypatch, damage):
    store, proof_path, proof, clean_path, queue_path, decisions_path = synthetic_proof(
        tmp_path, monkeypatch,
    )
    decisions = [json.loads(line) for line in decisions_path.read_text().splitlines()]
    if damage == "missing_decision":
        decisions.pop()
    elif damage == "duplicate_decision":
        decisions[-1] = decisions[0]
    elif damage == "wrong_source_version":
        decisions[0]["left_version"] = 999
    elif damage == "unsupported_label":
        decisions[0]["human_label"] = "maybe"
    elif damage == "not_reviewed":
        decisions[0]["human_reviewed"] = False
    elif damage == "missing_reviewer":
        decisions[0]["reviewer_id"] = ""
    elif damage == "missing_signoff":
        proof["calibration"]["signed_off_by"] = ""
    elif damage == "wrong_decision_hash":
        proof["calibration"]["decision_sha256"] = "0" * 64
    elif damage == "wrong_clean_hash":
        clean_path.write_text(clean_path.read_text() + "\n")
    elif damage == "wrong_queue_hash":
        queue_path.write_text(queue_path.read_text() + "\n")
    elif damage == "wrong_manifest_hash":
        proof["t06_manifest_sha256"] = "0" * 64
    elif damage == "false_count":
        proof["calibration"]["false_merge_count"] = 1
    if damage in {"missing_decision", "duplicate_decision", "wrong_source_version",
                  "unsupported_label", "not_reviewed", "missing_reviewer"}:
        write_jsonl(decisions_path, decisions)
        proof["calibration"]["decision_sha256"] = digest(decisions_path)
    proof_path.write_text(json.dumps(proof))
    try:
        with pytest.raises(ValueError, match="calibration proof"):
            construct_live_local(store, proof_path)
        assert store.connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE name='teacher_attempts'"
        ).fetchone()[0] == 0
    finally:
        store.close()
