"""Independent T03 storage and snapshot boundary checks."""

import hashlib
import json
from pathlib import Path

import pytest

from recipe_distillation.data_store import DataStore, SourceInput, verify_snapshot


def _source(text="自编：米1杯，煮10分钟。", **changes):
    return SourceInput.model_validate({
        "source_id": "qa-rice", "family_id": "qa-family",
        "url": "https://example.invalid/qa-rice",
        "fetched_at": "2026-11-18T08:00:00+08:00",
        "license_basis": "QA self-authored fixture; no external training rights implied",
        "raw_text": text, **changes,
    })


def _labeled(label=None):
    return {
        "label": label or {"ingredient": "米"}, "teacher_model": "qa-fixture",
        "prompt_version": "qa-v1", "evidence": [{"field_path": "ingredient", "quote": "米1杯"}],
        "estimated_fields": [],
    }


def _through_splits(store):
    version, created = store.import_source(_source())
    assert (version, created) == (1, True)
    task = store.create_task("qa-rice", 1, "extract_text", "qa-pipeline-v1")
    for layer, payload in (
        ("clean", {"text": "自编：米1杯，煮10分钟。"}),
        ("labeled", _labeled()),
        ("reviewed", {"reviewer_id": "qa", "decision": "approved", "reviewed_at": "2026-11-18T00:00:00Z"}),
        ("splits", {"split": "train"}),
    ):
        assert store.claim_stage(task, layer)
        store.complete_stage(task, layer, payload)
    return task


def test_duplicate_import_change_and_task_identity(tmp_path):
    store = DataStore(tmp_path / "ledger.sqlite")
    assert store.import_source(_source()) == (1, True)
    assert store.import_source(_source()) == (1, False)
    first = store.create_task("qa-rice", 1, "extract_text", "qa-v1")
    assert store.create_task("qa-rice", 1, "extract_text", "qa-v1") == first
    assert store.import_source(_source("自编：米2杯，煮10分钟。")) == (2, True)
    assert store.create_task("qa-rice", 2, "extract_text", "qa-v1") != first
    assert store.stage(first, "raw")["payload"]["text"] == _source().raw_text
    store.close()


def test_interrupted_failure_retry_persists_across_restart(tmp_path):
    db = tmp_path / "ledger.sqlite"
    store = DataStore(db)
    store.import_source(_source())
    task = store.create_task("qa-rice", 1, "extract_text", "qa-v1")
    assert store.claim_stage(task, "clean", max_attempts=2)
    store.close()
    store = DataStore(db)
    assert store.recover_running() == 1
    assert store.stage(task, "clean")["error_code"] == "interrupted"
    assert store.claim_stage(task, "clean", max_attempts=2)
    store.complete_stage(task, "clean", {"text": "干净正文"})
    assert store.stage(task, "clean")["attempts"] == 2
    assert not store.claim_stage(task, "clean", max_attempts=2)
    store.close()


def test_snapshot_reexport_hashes_trace_and_immutability(tmp_path):
    store = DataStore(tmp_path / "ledger.sqlite")
    task = _through_splits(store)
    root = tmp_path / "snapshots"
    first = store.export_snapshot(root, "qa-v1", {"fixture": True, "training_eligible": False})
    second = store.export_snapshot(root, "qa-v2", {"fixture": True, "training_eligible": False}, "qa-v1")
    first_manifest, second_manifest = verify_snapshot(first), verify_snapshot(second)
    assert first_manifest["files"] == second_manifest["files"]
    assert first_manifest["total_records"] == second_manifest["total_records"] == 5
    assert second_manifest["parent_version"] == "qa-v1"
    assert {entry["count"] for entry in first_manifest["files"].values()} == {1}
    split = json.loads((first / "splits.jsonl").read_text())
    assert split["task_id"] == task
    assert split["source_id"] == "qa-rice"
    assert split["source_version"] == 1
    assert split["mode"] == "extract_text"
    assert split["raw_text"] == _source().raw_text
    assert split["content_hash"] == hashlib.sha256(split["raw_text"].encode()).hexdigest()
    assert json.loads((first / "labeled.jsonl").read_text())["payload"]["prompt_version"] == "qa-v1"
    assert json.loads((first / "reviewed.jsonl").read_text())["payload"]["decision"] == "approved"
    with pytest.raises(FileExistsError):
        store.export_snapshot(root, "qa-v1", {"fixture": False})
    store.close()


@pytest.mark.parametrize("bad_version", ["../outside", "nested/v1", ".hidden", "", "v 1"])
def test_snapshot_version_rejects_path_escape(tmp_path, bad_version):
    store = DataStore(tmp_path / "ledger.sqlite")
    with pytest.raises(ValueError):
        store.export_snapshot(tmp_path / "snapshots", bad_version, {})
    store.close()


def test_parent_version_rejects_path_escape(tmp_path):
    store = DataStore(tmp_path / "ledger.sqlite")
    root = tmp_path / "snapshots"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "manifest.json").write_text("{}")
    with pytest.raises(ValueError):
        store.export_snapshot(root, "qa-v1", {}, parent_version="../outside")
    store.close()


def test_snapshot_verifier_rejects_manifest_file_escape(tmp_path):
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    external = tmp_path / "outside.jsonl"
    external.write_text("external\n")
    (snapshot / "manifest.json").write_text(json.dumps({
        "schema_version": "1.0", "version": "snapshot", "files": {
            "../outside.jsonl": {
                "count": 1, "sha256": hashlib.sha256(external.read_bytes()).hexdigest(),
            },
        },
    }))
    with pytest.raises(ValueError):
        verify_snapshot(snapshot)


def test_parent_directory_and_manifest_symlinks_are_rejected(tmp_path):
    store = DataStore(tmp_path / "ledger.sqlite")
    root = tmp_path / "snapshots"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "manifest.json").write_text("{}")
    (root / "linked-parent").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        store.export_snapshot(root, "qa-v1", {}, parent_version="linked-parent")
    parent = root / "real-parent"
    parent.mkdir()
    (parent / "manifest.json").symlink_to(outside / "manifest.json")
    with pytest.raises(ValueError):
        store.export_snapshot(root, "qa-v1", {}, parent_version="real-parent")
    store.close()


def test_snapshot_root_manifest_and_layer_symlinks_are_rejected(tmp_path):
    store = DataStore(tmp_path / "ledger.sqlite")
    snapshot = store.export_snapshot(tmp_path / "snapshots", "qa-v1", {})
    (tmp_path / "linked-snapshot").symlink_to(snapshot, target_is_directory=True)
    with pytest.raises(ValueError):
        verify_snapshot(tmp_path / "linked-snapshot")
    manifest = snapshot / "manifest.json"
    external_manifest = tmp_path / "external-manifest.json"
    external_manifest.write_bytes(manifest.read_bytes())
    manifest.unlink()
    manifest.symlink_to(external_manifest)
    with pytest.raises(ValueError):
        verify_snapshot(snapshot)
    manifest.unlink()
    manifest.write_bytes(external_manifest.read_bytes())
    layer = snapshot / "raw.jsonl"
    external_layer = tmp_path / "external-raw.jsonl"
    external_layer.write_bytes(layer.read_bytes())
    layer.unlink()
    layer.symlink_to(external_layer)
    with pytest.raises(ValueError):
        verify_snapshot(snapshot)
    store.close()


@pytest.mark.parametrize("mutation", ["missing", "extra", "negative_count", "boolean_count", "wrong_count", "bad_hash", "schema"])
def test_manifest_structure_count_hash_and_schema_are_checked(tmp_path, mutation):
    store = DataStore(tmp_path / "ledger.sqlite")
    snapshot = store.export_snapshot(tmp_path / "snapshots", "qa-v1", {})
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if mutation == "missing":
        manifest["files"].pop("raw.jsonl")
    elif mutation == "extra":
        manifest["files"]["extra.jsonl"] = manifest["files"]["raw.jsonl"]
    elif mutation == "negative_count":
        manifest["files"]["raw.jsonl"]["count"] = -1
    elif mutation == "boolean_count":
        manifest["files"]["raw.jsonl"]["count"] = False
    elif mutation == "wrong_count":
        manifest["files"]["raw.jsonl"]["count"] = 1
    elif mutation == "bad_hash":
        manifest["files"]["raw.jsonl"]["sha256"] = "0" * 64
    else:
        manifest["schema_version"] = "2.0"
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        verify_snapshot(snapshot)
    store.close()


@pytest.mark.parametrize("bad_total", [None, False, -1, 1, "0"])
def test_manifest_total_records_requires_exact_nonnegative_integer_sum(tmp_path, bad_total):
    store = DataStore(tmp_path / "ledger.sqlite")
    snapshot = store.export_snapshot(tmp_path / "snapshots", "qa-v1", {})
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if bad_total is None:
        manifest.pop("total_records")
    else:
        manifest["total_records"] = bad_total
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        verify_snapshot(snapshot)
    store.close()


@pytest.mark.parametrize("field,value", [("schema_version", "2.0"), ("layer", "clean")])
def test_rehashed_layer_rows_still_check_schema_and_layer(tmp_path, field, value):
    store = DataStore(tmp_path / "ledger.sqlite")
    _through_splits(store)
    snapshot = store.export_snapshot(tmp_path / "snapshots", "qa-v1", {})
    path = snapshot / "raw.jsonl"
    row = json.loads(path.read_text())
    row[field] = value
    content = (json.dumps(row) + "\n").encode()
    path.write_bytes(content)
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["raw.jsonl"]["sha256"] = hashlib.sha256(content).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        verify_snapshot(snapshot)
    store.close()


@pytest.mark.parametrize("secret_location", [
    {"apiKey": "qa-secret-marker"},
    {"outer": {"accessToken": "qa-secret-marker"}},
    {"outer": {"session_token": "qa-secret-marker"}},
    {"outer": {"accesstoken": "qa-secret-marker"}},
    {"outer": {"clientsecret": "qa-secret-marker"}},
    {"outer": {"ACCESS-TOKEN": "qa-secret-marker"}},
    {"outer": {"api_key": "qa-secret-marker"}},
    {"outer": {"privateKey": "qa-secret-marker"}},
])
def test_nested_and_camel_case_secret_keys_are_rejected(tmp_path, secret_location):
    store = DataStore(tmp_path / "ledger.sqlite")
    with pytest.raises(ValueError):
        store.export_snapshot(tmp_path / "snapshots", "qa-v1", secret_location)
    store.close()


@pytest.mark.parametrize("key", ["accessToken", "access_token", "accesstoken", "clientSecret", "clientsecret", "apiKey"])
def test_sensitive_url_query_keys_use_same_boundary(tmp_path, key):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _source(url=f"https://example.invalid/qa-rice?{key}=qa-marker")


def test_sensitive_nested_label_is_rejected_but_token_count_metadata_is_allowed(tmp_path):
    store = DataStore(tmp_path / "ledger.sqlite")
    store.import_source(_source())
    task = store.create_task("qa-rice", 1, "extract_text", "qa-v1")
    assert store.claim_stage(task, "clean")
    store.complete_stage(task, "clean", {"text": _source().raw_text})
    assert store.claim_stage(task, "labeled")
    with pytest.raises(ValueError):
        store.complete_stage(task, "labeled", _labeled({"outer": {"clientsecret": "qa-marker"}}))
    store.complete_stage(task, "labeled", _labeled({"token_count": 42, "tokenizer_version": "qa-v1"}))
    assert store.stage(task, "labeled")["status"] == "succeeded"
    store.close()


@pytest.mark.parametrize("secret_text", ["Bearer qa-secret-marker", "api_key=qa-secret-marker"])
def test_credential_text_cannot_enter_source(tmp_path, secret_text):
    store = DataStore(tmp_path / "ledger.sqlite")
    with pytest.raises(ValueError):
        store.import_source(_source(secret_text))
    store.close()


def test_synthetic_sample_is_verified_and_ineligible_for_training():
    sample = Path(__file__).parents[2] / "examples" / "t03_synthetic" / "sample-v1"
    manifest = verify_snapshot(sample)
    assert manifest["config"]["synthetic"] is True
    assert manifest["config"]["training_eligible"] is False
    assert {entry["count"] for entry in manifest["files"].values()} == {1}
