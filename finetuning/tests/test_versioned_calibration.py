"""Self-authored prepare fixtures; these are never human review evidence."""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

import recipe_distillation.finalize_versioned_calibration as finalize_module
import recipe_distillation.versioned_calibration as module
from recipe_distillation.cleaning import clean_text, jaccard, ngrams, run_cleaning
from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.finalize_versioned_calibration import finalize
from recipe_distillation.versioned_calibration import prepare

CURRENT_COMMIT = "a" * 40
HISTORY_COMMIT = "b" * 40


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                            for row in rows))


def _text(index: int) -> str:
    return (f"# 自编菜谱{index}\n## 必备食材\n- 豆腐 {index + 1} 个\n"
            "## 操作\n1. 把豆腐切成块，放入锅中。\n2. 加入清水煮熟，再盛入盘中。\n"
            "以上是自编结构测试文字，说明用具已备齐，材料名称与操作顺序均有明确记录。\n")


def _fixture(tmp_path: Path, monkeypatch) -> dict:
    database = tmp_path / "original.sqlite"
    store = DataStore(database)
    now = datetime.now(timezone.utc)
    current = []
    for index in range(80):
        source_id = f"self-authored-{index:02d}"
        raw = _text(index)
        row = {"source_id": source_id, "family_id": source_id,
               "url": f"https://github.com/test/repo/blob/{CURRENT_COMMIT}/{source_id}.md",
               "fetched_at": now.isoformat(), "license_basis": "SIMULATED fixture",
               "raw_text": raw, "content_hash": _sha(raw.encode())}
        current.append(row)
        if index < 60:
            version, _ = store.import_source(SourceInput(**{key: row[key] for key in (
                "source_id", "family_id", "url", "fetched_at", "license_basis", "raw_text")}))
            store.create_task(source_id, version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
    run = tmp_path / "original-run"
    manifest = run_cleaning(store, run, "v1")
    store.close()
    run_dir = run / "v1"
    original_manifest = run_dir / "manifest.json"
    manifest["clean_version"] = "t06-1.0"  # Original frozen format predates later source adapters.
    original_manifest.write_text(json.dumps(manifest))
    original_provenance = tmp_path / "original-provenance.json"
    original_provenance.write_text(json.dumps({"version": "legacy-v1", "clean_version": "t06-1.0",
        "files": manifest["files"], "input_commit": CURRENT_COMMIT,
        "input_dataset_sha256": "synthetic-original-dataset"}))
    current_sources = tmp_path / "current-sources.jsonl"
    _write_jsonl(current_sources, current)
    current_manifest = tmp_path / "current-manifest.json"
    current_manifest.write_text(json.dumps({"commit": CURRENT_COMMIT,
        "parent_dataset_sha256": "synthetic-original-dataset",
        "dataset_sha256": _sha(current_sources.read_bytes())}))
    history = []
    worksheet = []
    for index in range(56, 80):  # Four overlap the original 60; twenty are new current sources.
        current_row = current[index]
        source_id = current_row["source_id"]
        left_raw = _text(index).replace("再盛入盘中", "最后盛入盘中")
        left_url = f"https://github.com/test/repo/blob/{HISTORY_COMMIT}/{source_id}.md"
        pair = {"left": f"{source_id}@{HISTORY_COMMIT}",
                "right": f"{source_id}@{CURRENT_COMMIT}",
                "left_source_id": source_id, "right_source_id": source_id,
                "left_version": HISTORY_COMMIT, "right_version": CURRENT_COMMIT,
                "left_url": left_url, "right_url": current_row["url"],
                "left_sha256": _sha(left_raw.encode()),
                "right_sha256": current_row["content_hash"],
                "similarity": round(jaccard(ngrams(clean_text(left_raw)),
                                            ngrams(clean_text(current_row["raw_text"]))), 6),
                "exact": False}
        history.append(pair)
        worksheet.append({**{key: str(value) for key, value in pair.items()},
                          "left_raw_text": left_raw, "right_raw_text": current_row["raw_text"],
                          "human_label": "", "reviewer_id": "", "reviewed_at": ""})
    history_queue = tmp_path / "history-queue.jsonl"
    _write_jsonl(history_queue, history)
    history_manifest = tmp_path / "history-manifest.json"
    history_manifest.write_text(json.dumps({"pair_count": 24, "pairs": history,
        "queue_sha256": _sha(history_queue.read_bytes()), "calibration_signed_off": False}))
    history_worksheet = tmp_path / "history-worksheet.csv"
    with history_worksheet.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(worksheet[0]))
        writer.writeheader()
        writer.writerows(worksheet)
    args = {"original_database": database, "original_manifest": original_manifest,
            "original_provenance": original_provenance,
            "original_clean": run_dir / "clean.jsonl",
            "original_queue": run_dir / "review_pairs.jsonl",
            "history_manifest": history_manifest, "history_queue": history_queue,
            "history_worksheet": history_worksheet, "current_sources": current_sources,
            "current_manifest": current_manifest, "output_dir": tmp_path / "prepared-v1"}
    monkeypatch.setattr(module, "PINNED_INPUT_HASHES", {
        name: _sha(args[name].read_bytes()) for name in (
            "original_provenance", "history_manifest", "current_manifest")})
    return args


def test_prepare_preserves_frozen_prefix_and_maps_numeric_versions(tmp_path, monkeypatch):
    args = _fixture(tmp_path, monkeypatch)
    manifest = prepare(**args)
    output = args["output_dir"]
    assert manifest["files"]["clean.jsonl"]["count"] == 104
    assert manifest["files"]["review_pairs.jsonl"]["count"] == 124
    assert (output / "clean.jsonl").read_bytes().startswith(args["original_clean"].read_bytes())
    assert (output / "review_pairs.jsonl").read_bytes().startswith(args["original_queue"].read_bytes())
    mappings = [json.loads(row) for row in (output / "history_mapping.jsonl").read_text().splitlines()]
    assert len(mappings) == 24
    assert all(row["right"]["source_version"] == 1 and
               row["left"]["source_version"] == 2 for row in mappings)
    with sqlite3.connect(output / "sources.sqlite") as connection:
        assert connection.execute("SELECT count(*) FROM sources").fetchone()[0] == 104
        assert connection.execute("SELECT count(*) FROM tasks").fetchone()[0] == 104
    assert manifest["training_eligible"] is False
    assert manifest["calibration_signed_off"] is False
    assert manifest["history_fetched_at_semantics"] == "local_materialization_utc_not_remote_fetch"
    assert not (output / "decisions.jsonl").exists()
    assert json.loads((output / "provenance-proposal.json").read_text())["files"] == (
        manifest["files"]
    )
    with pytest.raises(FileExistsError):
        prepare(**args)


@pytest.mark.parametrize("damage", ["history_text", "history_score", "original_hash",
                                   "original_db_raw", "current_manifest"])
def test_prepare_rejects_mismatched_evidence_without_publishing(tmp_path, monkeypatch, damage):
    args = _fixture(tmp_path, monkeypatch)
    if damage == "history_text":
        text = args["history_worksheet"].read_text()
        args["history_worksheet"].write_text(text.replace("最后盛入盘中", "随意盛入盘中", 1))
    elif damage == "history_score":
        queue = [json.loads(row) for row in args["history_queue"].read_text().splitlines()]
        queue[0]["similarity"] = 0.5
        _write_jsonl(args["history_queue"], queue)
        history = json.loads(args["history_manifest"].read_text())
        history["pairs"] = queue
        history["queue_sha256"] = _sha(args["history_queue"].read_bytes())
        args["history_manifest"].write_text(json.dumps(history))
        monkeypatch.setitem(module.PINNED_INPUT_HASHES, "history_manifest",
                            _sha(args["history_manifest"].read_bytes()))
    elif damage == "original_hash":
        args["original_clean"].write_bytes(args["original_clean"].read_bytes() + b"\n")
    elif damage == "original_db_raw":
        with sqlite3.connect(args["original_database"]) as connection:
            connection.execute("UPDATE sources SET raw_text='altered' WHERE source_id='self-authored-00'")
    else:
        current = json.loads(args["current_manifest"].read_text())
        current["dataset_sha256"] = "0" * 64
        args["current_manifest"].write_text(json.dumps(current))
    with pytest.raises(ValueError):
        prepare(**args)
    assert not args["output_dir"].exists()


def _finalize_fixture(tmp_path, monkeypatch):
    args = _fixture(tmp_path, monkeypatch)
    prepare(**args)
    original = [json.loads(row) for row in args["original_queue"].read_text().splitlines()]
    decisions = tmp_path / "original-decisions.jsonl"
    _write_jsonl(decisions, [{**{field: pair[field] for field in (
        "left", "right", "left_source_id", "right_source_id", "left_version", "right_version")},
        "human_label": "different", "human_reviewed": True, "reviewer_id": "SIMULATED",
        "reviewed_at": "2026-12-04T00:00:00Z"} for pair in original])
    monkeypatch.setattr(finalize_module, "PINNED_ORIGINAL_DECISIONS_SHA256",
                        _sha(decisions.read_bytes()))
    return {"prepared_dir": args["output_dir"], "original_manifest": args["original_manifest"],
            "original_clean": args["original_clean"], "original_queue": args["original_queue"],
            "original_decisions": decisions, "history_manifest": args["history_manifest"],
            "history_queue": args["history_queue"],
            "history_worksheet": args["history_worksheet"],
            "output_dir": tmp_path / "unsigned-decisions-v1"}


def test_finalize_blank_history_keeps_original_decisions_unsigned(tmp_path, monkeypatch):
    args = _finalize_fixture(tmp_path, monkeypatch)
    result = finalize(**args)
    assert result["status"] == "INCOMPLETE_HISTORY_REVIEW"
    assert result["reviewed_pair_count"] == 100
    assert result["history_unreviewed_pair_count"] == 24
    assert result["cohorts"]["history"]["same_count"] == 0
    assert result["threshold_tradeoff"][0]["missed_merge_rate_among_same"] is None
    assert result["calibration_signed_off"] is False
    assert result["selected_threshold"] is None
    assert (args["output_dir"] / "decisions.jsonl").read_bytes() == (
        args["original_decisions"].read_bytes()
    )
    assert not (args["output_dir"] / "proof.json").exists()
    with pytest.raises(FileExistsError):
        finalize(**args)


def test_finalize_maps_one_submitted_history_decision(tmp_path, monkeypatch):
    args = _finalize_fixture(tmp_path, monkeypatch)
    with args["history_worksheet"].open(newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        fields = reader.fieldnames
    rows[0].update({"human_label": "same", "reviewer_id": "SIMULATED",
                    "reviewed_at": "2026-12-04T00:00:00Z"})
    with args["history_worksheet"].open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    result = finalize(**args)
    decisions = [json.loads(row) for row in (args["output_dir"] / "decisions.jsonl")
                 .read_text().splitlines()]
    mapping = json.loads((args["prepared_dir"] / "history_mapping.jsonl")
                         .read_text().splitlines()[0])
    assert len(decisions) == 101
    assert decisions[-1]["left"] == mapping["left"]["task_id"]
    assert decisions[-1]["left_version"] == 2
    assert result["cohorts"]["history"]["same_count"] == 1
    assert result["history_unreviewed_pair_count"] == 23
    assert result["calibration_signed_off"] is False


@pytest.mark.parametrize("damage", ["prepared_queue", "history_text", "original_decisions"])
def test_finalize_rejects_tampering_without_partial_output(tmp_path, monkeypatch, damage):
    args = _finalize_fixture(tmp_path, monkeypatch)
    if damage == "prepared_queue":
        path = args["prepared_dir"] / "review_pairs.jsonl"
        path.write_bytes(path.read_bytes() + b"\n")
    elif damage == "history_text":
        args["history_worksheet"].write_text(
            args["history_worksheet"].read_text().replace("最后盛入盘中", "随意盛入盘中", 1)
        )
    else:
        args["original_decisions"].write_bytes(args["original_decisions"].read_bytes() + b"\n")
    with pytest.raises(ValueError):
        finalize(**args)
    assert not args["output_dir"].exists()
