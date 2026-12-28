"""Independent T23 frozen approval and trial-reservation checks; no training."""

import json
import shutil
from pathlib import Path

import pytest

from recipe_distillation.pilot_training import PilotConfig
from recipe_distillation.t23_pilot import (
    _comparison_budget,
    _reserve_full_pilot,
    _sha_json,
)


def _approved_budget(tmp_path):
    config = PilotConfig.model_validate_json((Path(__file__).resolve().parents[2] /
                                              "configs/t15-pilot-v1.json").read_text())
    strict = {"pack_manifest_sha256": {"direct": "direct-sha", "layered": "layered-sha"}}
    comparison = {"case_count": 300, "paired_case_routes": 600}
    profile_sha = "profile-sha"
    path = tmp_path / "approval.json"
    approval = {"version": "t23-stage2-budget-2", "status": "frozen_before_training",
                "approved_by": "qa-fixture", "approved_at": "2026-12-01T00:00:00Z",
                "approval_path": str(path.resolve()),
                "strict_preflight_sha256": _sha_json(strict),
                "comparison_sha256": _sha_json(comparison),
                "qwen35_profile_sha256": profile_sha,
                "pack_manifest_sha256": strict["pack_manifest_sha256"],
                "max_trials_per_model": 1,
                "max_runtime_seconds_per_model": config.max_runtime_seconds,
                "max_spend_usd_per_model": config.max_spend_usd}
    path.write_text(json.dumps(approval), encoding="utf-8")
    checked = _comparison_budget(path, strict_report=strict, comparison=comparison,
                                 profile_sha=profile_sha, config=config)
    assert checked == approval
    return path, approval, strict, comparison, profile_sha, config


def test_one_approval_cannot_reserve_two_output_versions_or_parallel_trials(tmp_path):
    path, approval, *_ = _approved_budget(tmp_path)
    report = {"comparison_budget_identity": _sha_json(approval), "route": "direct"}
    first, second = tmp_path / "runs/v1", tmp_path / "runs/v2"
    with _reserve_full_pilot(path, report, first, None):
        with pytest.raises(ValueError, match="already running"):
            with _reserve_full_pilot(path, report, second, None):
                pytest.fail("parallel second trial admitted")
    with pytest.raises(ValueError, match="already reserved"):
        with _reserve_full_pilot(path, report, second, None):
            pytest.fail("later second trial admitted")
    with _reserve_full_pilot(path, report, first, first / "checkpoint-1"):
        pass
    with pytest.raises(ValueError, match="does not match"):
        with _reserve_full_pilot(path, report, second, second / "checkpoint-1"):
            pytest.fail("other output resumed the first approval")


def test_copied_or_changed_approval_cannot_open_new_ledger(tmp_path):
    path, approval, *_ = _approved_budget(tmp_path)
    report = {"comparison_budget_identity": _sha_json(approval)}
    with _reserve_full_pilot(path, report, tmp_path / "first", None):
        pass
    copied = tmp_path / "different-dir/approval.json"
    copied.parent.mkdir()
    shutil.copyfile(path, copied)
    with pytest.raises(ValueError, match="outside its approved path"):
        with _reserve_full_pilot(copied, report, tmp_path / "second", None):
            pytest.fail("copied approval admitted")
    approval["approved_at"] = "2026-12-01T00:00:01Z"
    path.write_text(json.dumps(approval), encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        with _reserve_full_pilot(path, report, tmp_path / "second", None):
            pytest.fail("edited approval admitted")


@pytest.mark.parametrize("field,value", [
    ("status", "BLOCKED_NOT_FROZEN"),
    ("max_trials_per_model", True),
    ("max_spend_usd_per_model", float("nan")),
    ("qwen35_profile_sha256", "wrong-profile"),
])
def test_budget_rejects_unfrozen_or_nonmatching_approval(tmp_path, field, value):
    path, approval, strict, comparison, profile_sha, config = _approved_budget(tmp_path)
    approval[field] = value
    path.write_text(json.dumps(approval), encoding="utf-8")
    with pytest.raises(ValueError, match="not frozen"):
        _comparison_budget(path, strict_report=strict, comparison=comparison,
                           profile_sha=profile_sha, config=config)
