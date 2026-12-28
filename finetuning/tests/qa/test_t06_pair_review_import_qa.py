"""Self-authored T06 worksheet import checks; no human review is claimed."""

import csv
import importlib.util
import json
import os
from pathlib import Path

import pytest


def _importer():
    default = Path(__file__).resolve().parents[2] / "scripts/import_pair_reviews.py"
    script = Path(os.environ.get("COOK_T06_REVIEW_IMPORT_SCRIPT", default))
    spec = importlib.util.spec_from_file_location("t06_pair_review_import_fixed", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _files(tmp_path, *, rows):
    queue, worksheet, output = (tmp_path / name for name in (
        "original_queue.jsonl", "worksheet.csv", "decisions.jsonl"))
    pair = {"left": "pair-left", "right": "pair-right", "left_source_id": "source-a",
            "right_source_id": "source-b", "left_version": 2, "right_version": 3}
    queue.write_text(json.dumps(pair) + "\n")
    fields = [*pair, "human_label", "reviewer_id", "reviewed_at"]
    with worksheet.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({**pair, **row})
    return queue, worksheet, output


def test_empty_worksheet_never_creates_review_decisions(tmp_path):
    importer = _importer()
    queue, worksheet, output = _files(tmp_path, rows=[])
    with pytest.raises(ValueError, match="no completed decisions"):
        importer.import_reviews(queue, worksheet, output)
    assert not output.exists()
    queue, worksheet, output = _files(tmp_path, rows=[{"human_label": "",
        "reviewer_id": "", "reviewed_at": ""}])
    with pytest.raises(ValueError, match="no completed decisions"):
        importer.import_reviews(queue, worksheet, output)
    assert not output.exists()


def test_complete_self_authored_row_keeps_original_pair_identity(tmp_path):
    importer = _importer()
    queue, worksheet, output = _files(tmp_path, rows=[{"human_label": "same",
        "reviewer_id": "SELF_AUTHORED_TEST_ONLY", "reviewed_at": "2026-11-30T08:00:00+08:00"}])
    assert importer.import_reviews(queue, worksheet, output) == 1
    decision = json.loads(output.read_text())
    original = json.loads(queue.read_text())
    assert {key: decision[key] for key in importer.IDENTITY_FIELDS} == original
    assert decision["human_label"] == "same" and decision["human_reviewed"] is True
    assert decision["reviewer_id"] == "SELF_AUTHORED_TEST_ONLY"
    with pytest.raises(FileExistsError):
        importer.import_reviews(queue, worksheet, output)


@pytest.mark.parametrize("change, message", [
    ({"left_version": 4}, "source identity changed"),
    ({"right_source_id": "other"}, "source identity changed"),
    ({"reviewed_at": "2026-11-30T08:00:00"}, "needs a timezone"),
])
def test_changed_source_or_naive_time_is_rejected(tmp_path, change, message):
    importer = _importer()
    row = {"human_label": "different", "reviewer_id": "SELF_AUTHORED_TEST_ONLY",
           "reviewed_at": "2026-11-30T08:00:00Z", **change}
    queue, worksheet, output = _files(tmp_path, rows=[row])
    with pytest.raises(ValueError, match=message):
        importer.import_reviews(queue, worksheet, output)
    assert not output.exists()


def test_duplicate_worksheet_pair_is_rejected_without_output(tmp_path):
    importer = _importer()
    row = {"human_label": "same", "reviewer_id": "SELF_AUTHORED_TEST_ONLY",
           "reviewed_at": "2026-11-30T00:00:00Z"}
    queue, worksheet, output = _files(tmp_path, rows=[row, row])
    with pytest.raises(ValueError, match="duplicate worksheet pair"):
        importer.import_reviews(queue, worksheet, output)
    assert not output.exists()


@pytest.mark.parametrize("side", ["left", "right"])
def test_queue_cannot_pin_only_one_recipe_text(tmp_path, side):
    importer = _importer()
    queue, worksheet, output = _files(tmp_path, rows=[{
        "human_label": "same", "reviewer_id": "TEST_ONLY",
        "reviewed_at": "2026-12-04T00:00:00+08:00",
    }])
    pair = json.loads(queue.read_text())
    pair[f"{side}_sha256"] = "a" * 64
    queue.write_text(json.dumps(pair) + "\n")
    with pytest.raises(ValueError, match="must pin both source texts"):
        importer.import_reviews(queue, worksheet, output)
    assert not output.exists()
