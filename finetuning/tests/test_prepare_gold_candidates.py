import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import prepare_gold_candidates as prep  # noqa: E402


def fixture(tmp_path):
    clean = tmp_path / "clean"
    row = dict(
        source_id="s",
        source_version=1,
        clean_text="汤",
        clean_hash=prep.sha("汤".encode()),
        family_id="family",
    )
    clean.write_text(json.dumps(row))
    manifest = tmp_path / "manifest"
    manifest.write_text(
        json.dumps({"files": {"clean.jsonl": {"sha256": prep.sha(clean.read_bytes()), "count": 1}}})
    )
    db = tmp_path / "source.sqlite"
    with sqlite3.connect(db) as conn:
        conn.executescript("""
        CREATE TABLE tasks(task_id,source_id,source_version,pipeline_version);
        CREATE TABLE stages(task_id,layer,status);
        INSERT INTO tasks VALUES('a','s',1,'t08-test'),('b','s',1,'t08-test');
        INSERT INTO stages VALUES('a','labeled','succeeded'),('b','labeled','failed');
        """)
    return db, clean, manifest


def test_grouping_read_only_and_quarantine(tmp_path, monkeypatch):
    db, clean, manifest = fixture(tmp_path)
    other = tmp_path / "other.sqlite"
    other.write_bytes(db.read_bytes())
    decisions = iter(["review_required", "label_invalid"])

    def verify(conn, task, index):
        assert task["task_id"] == "a"
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM tasks")
        return index["s", 1], dict(task_id="a", t09={"status": next(decisions)})

    monkeypatch.setattr(prep, "verify", verify)
    result = prep.prepare([db, db, other], clean, manifest)
    assert (
        result["source_count"]
        == result["reviewable_candidates"]
        == result["quarantined_candidates"]
        == 1
    )
    assert result["sources"][0]["quarantine"][0]["database"] == str(other)
    assert result["training_eligible"] is False


def test_bad_hash(tmp_path):
    db, clean, manifest = fixture(tmp_path)
    clean.write_text("{}")
    with pytest.raises(ValueError, match="hash mismatch"):
        prep.prepare([db], clean, manifest)


def test_missing_source(tmp_path):
    db, clean, manifest = fixture(tmp_path)
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE sources(source_id,version)")
    with pytest.raises(ValueError, match="Missing T03"):
        prep.prepare([db], clean, manifest)
