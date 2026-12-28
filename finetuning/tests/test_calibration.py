"""Self-authored T06 threshold examples; none are human review evidence."""

import csv
import hashlib
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from recipe_distillation.calibration import calibration_counts, report


def _fixture(tmp_path):
    values = (("a", "b", 0.95, False, "same"),
              ("c", "d", 0.90, False, "different"),
              ("e", "f", 0.40, False, "same"),
              ("g", "h", 0.20, True, "different"))
    rows = [{"left": left, "right": right, "left_source_id": left,
             "right_source_id": right, "left_version": 1, "right_version": 1,
             "similarity": score, "exact": exact, "human_label": None,
             "human_reviewed": False} for left, right, score, exact, _ in values]
    queue = tmp_path / "review_pairs.jsonl"
    queue.write_text("".join(json.dumps(row) + "\n" for row in rows))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"clean_version": "t06-1.0", "threshold": 0.88,
        "files": {"review_pairs.jsonl": {"count": len(rows),
            "sha256": hashlib.sha256(queue.read_bytes()).hexdigest()}}}))
    worksheet = tmp_path / "worksheet.csv"
    with worksheet.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("left", "right", "left_source_id",
            "right_source_id", "left_version", "right_version", "human_label",
            "reviewer_id", "reviewed_at"))
        writer.writeheader()
        for row, (_, _, _, _, label) in zip(rows, values, strict=True):
            writer.writerow({**{field: row[field] for field in (
                "left", "right", "left_source_id", "right_source_id",
                "left_version", "right_version")},
                             "human_label": label, "reviewer_id": "SIMULATED",
                             "reviewed_at": "2026-12-02T00:00:00Z"})
    decisions = tmp_path / "decisions.jsonl"
    script = Path(__file__).resolve().parents[1] / "scripts/import_pair_reviews.py"
    assert runpy.run_path(str(script))["import_reviews"](queue, worksheet, decisions) == 4
    return queue, decisions, manifest


def test_report_uses_inclusive_threshold_and_exact_override(tmp_path):
    queue, decisions, manifest = _fixture(tmp_path)
    result = report(queue, decisions, manifest)
    assert result["status"] == "INCOMPLETE_REVIEW"
    assert result["selected_threshold"] is None
    assert result["calibration_signed_off"] is False
    assert result["original_threshold_counts"]["false_merge_count"] == 2
    assert result["original_threshold_counts"]["missed_merge_count"] == 1
    high = next(row for row in result["threshold_tradeoff"] if row["threshold"] == 1)
    assert high["false_merge_count"] == 1  # Exact overrides any similarity threshold.
    assert high["missed_merge_count"] == 2
    assert any(row["false_merge_count"] == 1 and row["missed_merge_count"] == 1
               for row in result["threshold_tradeoff"])


def test_unsigned_single_class_report_keeps_partial_cohort_statistics(tmp_path):
    queue, decisions, manifest = _fixture(tmp_path)
    rows = [json.loads(line) for line in decisions.read_text().splitlines()]
    for row in rows:
        row["human_label"] = "different"
    decisions.write_text("".join(json.dumps(row) + "\n" for row in rows))
    result = report(queue, decisions, manifest)
    assert result["calibration_signed_off"] is False
    assert result["selected_threshold"] is None
    assert result["original_threshold_counts"]["same_count"] == 0
    assert result["original_threshold_counts"]["different_count"] == len(rows)
    for row in result["threshold_tradeoff"]:
        assert row["missed_merge_rate_among_same"] is None
        assert row["false_merge_rate_among_different"] is not None


def test_report_rejects_source_mismatch_and_tampered_queue(tmp_path):
    queue, decisions, manifest = _fixture(tmp_path)
    changed = [json.loads(line) for line in decisions.read_text().splitlines()]
    changed[0]["left_source_id"] = "other-source"
    decisions.write_text("".join(json.dumps(row) + "\n" for row in changed))
    with pytest.raises(ValueError, match="source mismatch"):
        report(queue, decisions, manifest)
    queue.write_text(queue.read_text() + "\n")
    with pytest.raises(ValueError, match="original review queue differs"):
        report(queue, decisions, manifest)


def test_calibration_rejects_duplicate_or_naive_decisions(tmp_path):
    queue, decisions, _ = _fixture(tmp_path)
    original = [json.loads(line) for line in queue.read_text().splitlines()]
    decided = [json.loads(line) for line in decisions.read_text().splitlines()]
    with pytest.raises(ValueError, match="repeated"):
        calibration_counts(original, decided + [decided[0]], 0.88)
    decided[0]["reviewed_at"] = "2026-12-02T00:00:00"
    with pytest.raises(ValueError, match="timezone"):
        calibration_counts(original, decided, 0.88)


def test_calibration_cli_persists_immutable_unsigned_report(tmp_path):
    queue, decisions, manifest = _fixture(tmp_path)
    output = tmp_path / "report.json"
    script = Path(__file__).resolve().parents[1] / "scripts/report_pair_calibration.py"
    command = [sys.executable, str(script), "--queue", str(queue), "--decisions",
               str(decisions), "--manifest", str(manifest), "--output", str(output)]
    env = {**os.environ, "PYTHONPATH": "backend:finetuning/src"}
    first = subprocess.run(command, capture_output=True, text=True, env=env, check=True)
    assert json.loads(first.stdout)["status"] == "INCOMPLETE_REVIEW"
    assert json.loads(output.read_text())["calibration_signed_off"] is False
    second = subprocess.run(command, capture_output=True, text=True, env=env)
    assert second.returncode != 0 and "File exists" in second.stderr
