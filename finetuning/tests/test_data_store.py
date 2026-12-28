import json

import pytest
from pydantic import ValidationError

from recipe_distillation.data_store import DataStore, SourceInput, verify_snapshot


def source(text="合成菜谱：米饭1杯，煮10分钟。", **overrides):
    return SourceInput.model_validate({
        "source_id": "synthetic-rice", "family_id": "family-rice",
        "url": "https://example.invalid/synthetic-rice",
        "fetched_at": "2026-11-18T09:00:00+08:00",
        "license_basis": "Self-authored synthetic fixture; no third-party content",
        "raw_text": text, **overrides,
    })


def populate(store):
    version, _ = store.import_source(source())
    task_id = store.create_task("synthetic-rice", version, "extract_text", "pipeline-1")
    assert store.claim_stage(task_id, "clean")
    store.complete_stage(task_id, "clean", {"text": source().raw_text})
    assert store.claim_stage(task_id, "labeled")
    store.complete_stage(task_id, "labeled", {
        "label": {"ingredient": "米饭", "duration_seconds": 600},
        "teacher_model": "synthetic-human-label", "prompt_version": "fixture-1",
        "evidence": [{"field_path": "ingredient", "quote": "米饭1杯"}],
        "estimated_fields": [],
    })
    assert store.claim_stage(task_id, "reviewed")
    store.complete_stage(task_id, "reviewed", {
        "reviewer_id": "fixture-author", "decision": "approved",
        "reviewed_at": "2026-11-18T01:00:00Z",
    })
    assert store.claim_stage(task_id, "splits")
    store.complete_stage(task_id, "splits", {"split": "train"})
    return task_id


def test_source_import_is_idempotent_but_changed_text_gets_new_version(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    assert store.import_source(source()) == (1, True)
    assert store.import_source(source()) == (1, False)
    assert store.import_source(source("合成菜谱：米饭2杯，煮15分钟。")) == (2, True)
    assert store.import_source(source("合成菜谱：米饭2杯，煮15分钟。")) == (2, False)
    assert store.import_source(source("合成菜谱：米饭2杯，煮15分钟。", license_basis="Updated license")) == (3, True)
    with pytest.raises(ValueError, match="family"):
        store.import_source(source("变化", family_id="other-family"))
    first = store.create_task("synthetic-rice", 1, "extract_text", "v1")
    assert store.create_task("synthetic-rice", 1, "extract_text", "v1") == first
    assert store.create_task("synthetic-rice", 2, "extract_text", "v1") != first
    store.close()


def test_stage_failure_retry_and_ordered_recovery(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    store.import_source(source())
    task = store.create_task("synthetic-rice", 1, "extract_text", "v1")
    with pytest.raises(ValueError, match="previous"):
        store.claim_stage(task, "labeled")
    assert store.claim_stage(task, "clean", max_attempts=2)
    store.fail_stage(task, "clean", "parse_error")
    assert store.stage(task, "clean")["status"] == "failed"
    assert store.stage(task, "clean")["attempts"] == 1
    assert store.claim_stage(task, "clean", max_attempts=2)
    assert store.stage(task, "clean")["attempts"] == 2
    store.complete_stage(task, "clean", {"text": "清理后的原文"})
    assert store.stage(task, "clean")["payload"]["text"] == "清理后的原文"
    assert not store.claim_stage(task, "clean", max_attempts=2)
    with pytest.raises(ValueError, match="not running"):
        store.complete_stage(task, "clean", {"text": "覆盖"})
    store.close()


@pytest.mark.parametrize("status", ["succeeded", "failed"])
def test_stage_result_does_not_commit_an_outer_transaction(tmp_path, status):
    db = tmp_path / "db.sqlite"
    store = DataStore(db)
    try:
        with pytest.raises(RuntimeError, match="cancel transaction"):
            with store.atomic_write():
                version, _ = store.import_source(source())
                task = store.create_task("synthetic-rice", version, "extract_text", "v1")
                assert store.claim_stage(task, "clean")
                if status == "succeeded":
                    store.complete_stage(task, "clean", {"text": "清理后的原文"})
                else:
                    store.fail_stage(task, "clean", "parse_error")
                assert store.stage(task, "clean")["status"] == status
                raise RuntimeError("cancel transaction")
    finally:
        store.close()

    reopened = DataStore(db)
    try:
        assert reopened.stage(task, "clean") is None
        assert reopened.connection.execute("SELECT count(*) FROM sources").fetchone()[0] == 0
    finally:
        reopened.close()


def test_interrupted_stage_is_retryable_with_attempt_budget(tmp_path):
    db = tmp_path / "db.sqlite"
    store = DataStore(db)
    store.import_source(source())
    task = store.create_task("synthetic-rice", 1, "extract_text", "v1")
    assert store.claim_stage(task, "clean", max_attempts=2)
    store.close()
    restarted = DataStore(db)
    assert restarted.recover_running() == 1
    assert restarted.stage(task, "clean")["error_code"] == "interrupted"
    assert restarted.claim_stage(task, "clean", max_attempts=2)
    restarted.fail_stage(task, "clean", "still_failed")
    assert not restarted.claim_stage(task, "clean", max_attempts=2)
    restarted.close()


def test_snapshot_is_immutable_reproducible_and_traceable(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    task = populate(store)
    root = tmp_path / "snapshots"
    first = store.export_snapshot(root, "v1", {"pipeline": "synthetic-fixture"})
    manifest = verify_snapshot(first)
    assert all(item["count"] == 1 for item in manifest["files"].values())
    row = json.loads((first / "splits.jsonl").read_text())
    assert row["task_id"] == task
    assert row["source_version"] == 1
    assert row["raw_text"] == source().raw_text
    assert row["family_id"] == "family-rice"
    assert row["license_basis"].startswith("Self-authored")
    label = json.loads((first / "labeled.jsonl").read_text())["payload"]
    assert label["prompt_version"] == "fixture-1"
    assert label["evidence"][0]["quote"] == "米饭1杯"
    with pytest.raises(FileExistsError, match="immutable"):
        store.export_snapshot(root, "v1", {"pipeline": "changed"})
    second = store.export_snapshot(root, "v2", {"pipeline": "synthetic-fixture"}, "v1")
    second_manifest = verify_snapshot(second)
    assert second_manifest["parent_version"] == "v1"
    assert second_manifest["files"] == manifest["files"]
    (second / "raw.jsonl").write_text("tampered\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_snapshot(second)
    store.close()


def test_sensitive_fields_and_credentials_are_rejected(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    with pytest.raises(ValidationError):
        source(api_key="do-not-write")
    with pytest.raises(ValidationError):
        source(url="https://user:password@example.invalid/recipe")
    with pytest.raises(ValidationError):
        source(url="https://example.invalid/recipe?api_key=forbidden")
    with pytest.raises(ValueError, match="credential-like"):
        store.import_source(source("bearer forbidden-value"))
    store.import_source(source())
    task = store.create_task("synthetic-rice", 1, "extract_text", "v1")
    assert store.claim_stage(task, "clean")
    store.complete_stage(task, "clean", {"text": "clean"})
    assert store.claim_stage(task, "labeled")
    with pytest.raises(ValueError, match="sensitive"):
        store.complete_stage(task, "labeled", {
            "label": {"ingredient": "rice", "api_key": "forbidden"},
            "teacher_model": "fixture", "prompt_version": "v1",
            "evidence": [], "estimated_fields": [],
        })
    with pytest.raises(ValueError, match="sensitive"):
        store.export_snapshot(tmp_path / "out", "v1", {"access_token": "forbidden"})
    store.close()


def test_rejected_review_cannot_enter_training_split(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    store.import_source(source())
    task = store.create_task("synthetic-rice", 1, "extract_text", "v1")
    store.claim_stage(task, "clean")
    store.complete_stage(task, "clean", {"text": source().raw_text})
    store.claim_stage(task, "labeled")
    store.complete_stage(task, "labeled", {
        "label": {}, "teacher_model": "fixture", "prompt_version": "v1",
        "evidence": [], "estimated_fields": [],
    })
    store.claim_stage(task, "reviewed")
    store.complete_stage(task, "reviewed", {
        "reviewer_id": "fixture-author", "decision": "rejected",
        "reviewed_at": "2026-11-18T00:00:00Z",
    })
    with pytest.raises(ValueError, match="approved"):
        store.claim_stage(task, "splits")
    store.close()


def test_nested_camel_case_secret_is_rejected(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    for key in ("accessToken", "access_token", "access-token", "accesstoken",
                "ACCESS_TOKEN", "session_token", "sessiontoken", "clientSecret",
                "clientsecret", "private_key", "privatekey", "apiKey", "apikey",
                "password", "credential", "authorization", "cookie"):
        with pytest.raises(ValueError, match="sensitive"):
            store.export_snapshot(tmp_path / "snapshots", "v1", {"outer": {key: "marker"}})
    safe = store.export_snapshot(tmp_path / "snapshots", "v1", {"token_count": 3,
                                                                "tokenizer_version": "fixture"})
    assert verify_snapshot(safe)["config"]["token_count"] == 3
    store.close()


def test_sensitive_query_keys_use_same_normalization(tmp_path):
    for key in ("accessToken", "access_token", "access-token", "accesstoken",
                "clientSecret", "client_secret", "clientsecret", "apiKey"):
        with pytest.raises(ValidationError):
            source(url=f"https://example.invalid/recipe?{key}=marker")


def test_parent_version_cannot_escape_snapshot_root(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="parent"):
        store.export_snapshot(tmp_path / "snapshots", "v1", {}, parent_version="../outside")
    store.close()


def test_manifest_cannot_read_outside_file_or_symlink(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    snapshot = store.export_snapshot(tmp_path / "snapshots", "v1", {})
    manifest = json.loads((snapshot / "manifest.json").read_text())
    manifest["files"]["../outside.jsonl"] = manifest["files"].pop("raw.jsonl")
    (snapshot / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="known layer"):
        verify_snapshot(snapshot)
    manifest["files"]["raw.jsonl"] = manifest["files"].pop("../outside.jsonl")
    (snapshot / "manifest.json").write_text(json.dumps(manifest))
    (snapshot / "raw.jsonl").unlink()
    outside = tmp_path / "outside.jsonl"
    outside.write_text("")
    (snapshot / "raw.jsonl").symlink_to(outside)
    with pytest.raises(ValueError, match="within snapshot"):
        verify_snapshot(snapshot)
    store.close()


def test_snapshot_rejects_wrong_layer_even_with_recomputed_hash(tmp_path):
    import hashlib

    store = DataStore(tmp_path / "db.sqlite")
    snapshot = store.export_snapshot(tmp_path / "snapshots", "v1", {})
    row = {"schema_version": "1.0", "layer": "clean"}
    content = (json.dumps(row) + "\n").encode()
    (snapshot / "raw.jsonl").write_bytes(content)
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["raw.jsonl"] = {"count": 1, "sha256": hashlib.sha256(content).hexdigest()}
    manifest["total_records"] = 1
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="layer/schema"):
        verify_snapshot(snapshot)
    store.close()


def test_parent_symlink_is_rejected(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    root = tmp_path / "snapshots"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "manifest.json").write_text("{}")
    root.mkdir()
    (root / "linked").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="within root"):
        store.export_snapshot(root, "v2", {}, parent_version="linked")
    store.close()


def test_manifest_rejects_boolean_count_or_inconsistent_total(tmp_path):
    store = DataStore(tmp_path / "db.sqlite")
    snapshot = store.export_snapshot(tmp_path / "snapshots", "v1", {})
    path = snapshot / "manifest.json"
    original = json.loads(path.read_text())
    original["files"]["raw.jsonl"]["count"] = False
    path.write_text(json.dumps(original))
    with pytest.raises(ValueError, match="count"):
        verify_snapshot(snapshot)
    original["files"]["raw.jsonl"]["count"] = 0
    original["total_records"] = 1
    path.write_text(json.dumps(original))
    with pytest.raises(ValueError, match="total record"):
        verify_snapshot(snapshot)
    store.close()
