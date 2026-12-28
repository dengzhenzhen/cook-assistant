import pytest

from recipe_distillation.app_teacher import _sha
from recipe_distillation.app_teacher_review import (
    audit_review_progress,
    sign_review,
    verify_signoff,
)


@pytest.fixture
def sample():
    row = {"field_path": "name", "value_sha256": _sha('"蒸蛋"'), "verdict": "supported",
           "evidence_quote": "蒸蛋", "note": ""}
    record = {"receipt_sha256": "b" * 64, "capture_sha256": "c" * 64, "rows": [row]}
    progress = {"version": "app-teacher-review-progress-1", "reviewer": "fixture", "records": [record]}
    sheet = {**record, "field_reviews": [dict(row, estimated=False)], "approval_template": {},
             "source": {"text": "蒸蛋的做法"}, "raw_answer": '{"name":"蒸蛋"}',
             "raw_answer_sha256": _sha('{"name":"蒸蛋"}'), "canonical_answer": {"name": "蒸蛋"}}
    digest = audit_review_progress(sheet, progress)["progress_sha256"]
    return sheet, progress, dict(confirm_human_review=True, confirm_progress_sha256=digest)


def test_signoff_verifies_but_never_approves_training(sample):
    sheet, progress, flags = sample
    signed = sign_review(sheet, progress, "fixture", **flags)
    verified = verify_signoff(sheet, progress, "fixture", signed)
    assert verified["status"] == "SIGNOFF_BINDINGS_VERIFIED"
    assert all(not record["training_eligible"] and not record["gold_eligible"] for record in (signed, verified))
    for key in ("reviewer_id", "record_sha256", "canonical_answer_sha256", "signed_at", "signoff_sha256"):
        with pytest.raises(ValueError):
            verify_signoff(sheet, progress, "fixture", {**signed, key: "edited"})
    progress["records"][0]["rows"][0]["note"] = "changed"
    with pytest.raises(ValueError):
        verify_signoff(sheet, progress, "fixture", signed)
    with pytest.raises(ValueError):
        sign_review(sheet, progress, "fixture", **flags)


@pytest.mark.parametrize("verdict", ["unknown", "unsupported", "", "authorized_estimate"])
def test_signoff_rejects_incomplete_and_disputed_decisions(sample, verdict):
    sheet, progress, flags = sample
    progress["records"][0]["rows"][0]["verdict"] = verdict
    flags["confirm_progress_sha256"] = audit_review_progress(sheet, progress)["progress_sha256"]
    with pytest.raises(ValueError, match="uncontested"):
        sign_review(sheet, progress, "fixture", **flags)


def test_requires_named_reviewer_confirmation_and_matching_evidence(sample):
    sheet, progress, flags = sample
    for reviewer in ("", "other"):
        with pytest.raises(ValueError):
            sign_review(sheet, progress, reviewer, **flags)
    with pytest.raises(ValueError):
        sign_review(sheet, progress, "fixture", **{**flags, "confirm_human_review": False})
    with pytest.raises(ValueError):
        sign_review({**sheet, "approval_template": None}, progress, "fixture", **flags)
    with pytest.raises(ValueError):
        sign_review({**sheet, "raw_answer": "edited"}, progress, "fixture", **flags)
    progress["records"][0]["rows"].clear()
    with pytest.raises(ValueError):
        sign_review(sheet, progress, "fixture", **flags)


def test_legacy_summary_cannot_be_verified_as_field_signoff(sample):
    sheet, progress, _ = sample
    legacy = {"receipt_sha256": sheet["receipt_sha256"], "reviewer_id": "fixture",
              "decision": "approve", "reason": "summary only"}
    with pytest.raises(ValueError, match="missing signoff"):
        verify_signoff(sheet, progress, "fixture", legacy)


@pytest.mark.parametrize("verdict", ["supported", "authorized_estimate"])
def test_unchanged_automated_draft_note_blocks_signoff(sample, verdict):
    sheet, progress, flags = sample
    sheet["field_reviews"][0]["estimated"] = verdict == "authorized_estimate"
    progress["records"][0]["rows"][0].update(verdict=verdict, note="【自动草稿，待核】暂估 1 人份。")
    audit = audit_review_progress(sheet, progress)
    assert audit["status"] == "PENDING" and audit["pending_fields"] == ["name"]
    flags["confirm_progress_sha256"] = audit["progress_sha256"]
    with pytest.raises(ValueError, match="uncontested"):
        sign_review(sheet, progress, "fixture", **flags)
