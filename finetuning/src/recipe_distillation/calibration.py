"""T06 reviewed-pair threshold counts; human signoff remains outside this module."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from pathlib import Path


def read_jsonl(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("T06 queue and decisions must contain JSON objects")
    return rows


def calibration_counts(queue: list[dict], decisions: list[dict], threshold: float) -> dict:
    """Use the same inclusive similarity-or-exact rule as the T08 live gate."""
    if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("invalid calibrated threshold")
    pairs = {}
    for row in queue:
        key = (row["left"], row["right"])
        if key in pairs or type(row.get("exact")) is not bool or type(row.get("similarity")) not in (
                int, float) or not math.isfinite(row["similarity"]) or not 0 <= row[
                    "similarity"] <= 1:
            raise ValueError("invalid or duplicate T06 queue pair")
        pairs[key] = row
    seen = set()
    reviewers = set()
    false_merge = missed_merge = same = different = 0
    for decision in decisions:
        key = (decision["left"], decision["right"])
        original = pairs.get(key)
        if original is None or key in seen:
            raise ValueError("unmatched or repeated T06 decision")
        for field in ("left_source_id", "right_source_id", "left_version", "right_version"):
            if decision.get(field) != original[field]:
                raise ValueError("T06 decision source mismatch")
        if (decision.get("human_label") not in ("same", "different") or
                decision.get("human_reviewed") is not True or
                not isinstance(decision.get("reviewer_id"), str) or
                not decision["reviewer_id"].strip()):
            raise ValueError("invalid T06 human decision")
        reviewed_at = datetime.fromisoformat(decision["reviewed_at"].replace("Z", "+00:00"))
        if reviewed_at.tzinfo is None or reviewed_at.utcoffset() is None:
            raise ValueError("T06 review time needs timezone")
        seen.add(key)
        reviewers.add(decision["reviewer_id"])
        predicted_same = original["similarity"] >= threshold or original["exact"]
        if decision["human_label"] == "same":
            same += 1
            missed_merge += not predicted_same
        else:
            different += 1
            false_merge += predicted_same
    return {"reviewed_pair_count": len(seen), "same_count": same,
            "different_count": different, "false_merge_count": false_merge,
            "missed_merge_count": missed_merge, "reviewer_ids": sorted(reviewers)}


def report(queue_path: Path, decisions_path: Path, manifest_path: Path) -> dict:
    """Describe reviewed tradeoffs only; never create a calibrated threshold or signoff."""
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    queue_bytes = queue_path.read_bytes()
    decision_bytes = decisions_path.read_bytes()
    expected = manifest.get("files", {}).get("review_pairs.jsonl", {})
    if (manifest.get("clean_version") != "t06-1.0" or
            expected.get("sha256") != hashlib.sha256(queue_bytes).hexdigest()):
        raise ValueError("T06 original review queue differs from its manifest")
    queue = read_jsonl(queue_path)
    decisions = read_jsonl(decisions_path)
    if len(queue) != expected.get("count"):
        raise ValueError("T06 original review queue count differs from manifest")
    baseline = manifest.get("threshold")
    # Validate the supplied human records even when fewer than 100 are reviewed.
    current = calibration_counts(queue, decisions, baseline)
    reviewed_keys = {(row["left"], row["right"]) for row in decisions}
    scores = sorted({float(pair["similarity"]) for pair in queue
                     if (pair["left"], pair["right"]) in reviewed_keys})
    candidates = {0.0, 1.0, float(baseline), *scores}
    candidates.update((left + right) / 2 for left, right in zip(scores, scores[1:]))
    rows = []
    for threshold in sorted(candidates):
        counts = calibration_counts(queue, decisions, threshold)
        rows.append({"threshold": threshold, **counts,
            "false_merge_rate_among_different": counts["false_merge_count"] /
                counts["different_count"] if counts["different_count"] else None,
            "missed_merge_rate_among_same": counts["missed_merge_count"] /
                counts["same_count"] if counts["same_count"] else None})
    return {"report_version": "t06-calibration-report-1",
            "status": "REVIEW_REQUIRED" if len(decisions) >= 100 else "INCOMPLETE_REVIEW",
            "calibration_signed_off": False, "selected_threshold": None,
            "original_threshold": baseline, "original_threshold_counts": current,
            "queue_count": len(queue), "unreviewed_pair_count": len(queue) - len(decisions),
            "evidence_sha256": {"manifest": hashlib.sha256(manifest_bytes).hexdigest(),
                "review_pairs": hashlib.sha256(queue_bytes).hexdigest(),
                "decisions": hashlib.sha256(decision_bytes).hexdigest()},
            "threshold_tradeoff": rows,
            "scope": "reviewed queue pairs only; external human identity and T08 signoff remain unverified"}
