"""Independent offline T06 report checks with self-authored, unreviewed-by-humans rows."""

import hashlib
import json

import pytest

from recipe_distillation.calibration import report


def _write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))


def _fixture(tmp_path):
    queue = []
    decisions = []
    for index in range(100):
        score, exact, label = {
            0: (0.88, False, "different"),
            1: (0.87, False, "same"),
            2: (0.20, True, "different"),
            3: (0.10, False, "same"),
        }.get(index, (0.10, False, "different"))
        pair = {"left": f"task-{index:03d}-left", "right": f"task-{index:03d}-right",
                "left_source_id": f"source-{index:03d}-left",
                "right_source_id": f"source-{index:03d}-right",
                "left_version": 1, "right_version": 1,
                "similarity": score, "exact": exact,
                "same_original_family": index == 3,
                "human_label": None, "human_reviewed": False}
        queue.append(pair)
        decisions.append({**pair, "human_label": label, "human_reviewed": True,
                          "reviewer_id": "SIMULATED-FIXTURE-ONLY",
                          "reviewed_at": "2026-12-02T08:00:00+08:00"})
    queue_path = tmp_path / "review_pairs.jsonl"
    decisions_path = tmp_path / "decisions.jsonl"
    manifest_path = tmp_path / "manifest.json"
    _write_jsonl(queue_path, queue)
    manifest_path.write_text(json.dumps({"clean_version": "t06-1.0", "threshold": 0.88,
        "files": {"review_pairs.jsonl": {"count": 100,
            "sha256": hashlib.sha256(queue_path.read_bytes()).hexdigest()}}}))
    return queue, decisions, queue_path, decisions_path, manifest_path


@pytest.mark.parametrize("reviewed,status", [(0, "INCOMPLETE_REVIEW"),
                                                (99, "INCOMPLETE_REVIEW"),
                                                (100, "REVIEW_REQUIRED")])
def test_report_counts_real_queue_coverage_but_never_signs_off(tmp_path, reviewed, status):
    _, decisions, queue_path, decisions_path, manifest_path = _fixture(tmp_path)
    _write_jsonl(decisions_path, decisions[:reviewed])
    original = {path: path.read_bytes() for path in (queue_path, decisions_path, manifest_path)}
    result = report(queue_path, decisions_path, manifest_path)
    assert result["status"] == status
    assert result["queue_count"] == 100
    assert result["original_threshold_counts"]["reviewed_pair_count"] == reviewed
    assert result["unreviewed_pair_count"] == 100 - reviewed
    assert result["calibration_signed_off"] is False
    assert result["selected_threshold"] is None
    assert result["evidence_sha256"]["decisions"] == hashlib.sha256(
        decisions_path.read_bytes()).hexdigest()
    assert all(path.read_bytes() == content for path, content in original.items())
    if reviewed == 100:
        counts = result["original_threshold_counts"]
        assert (counts["false_merge_count"], counts["missed_merge_count"]) == (2, 2)
        assert (counts["same_count"], counts["different_count"]) == (2, 98)
        assert next(row for row in result["threshold_tradeoff"] if row["threshold"] == 0.88)[
            "false_merge_count"] == 2


def test_report_rejects_duplicate_and_changed_source_version(tmp_path):
    _, decisions, queue_path, decisions_path, manifest_path = _fixture(tmp_path)
    decisions[-1] = decisions[0]
    _write_jsonl(decisions_path, decisions)
    with pytest.raises(ValueError, match="repeated"):
        report(queue_path, decisions_path, manifest_path)
    decisions[-1] = {**decisions[0], "left": "task-099-left",
                     "right": "task-099-right", "left_source_id": "source-099-left",
                     "right_source_id": "source-099-right", "left_version": 2}
    _write_jsonl(decisions_path, decisions)
    with pytest.raises(ValueError, match="source mismatch"):
        report(queue_path, decisions_path, manifest_path)
