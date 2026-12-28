from copy import deepcopy

import pytest

from recipe_distillation.app_correction import corrected_worksheet, correction_template
from recipe_distillation.app_teacher import capture_app_text
from recipe_distillation.app_teacher_review import (
    audit_review_progress,
    sign_review,
    verify_signoff,
    worksheet_from_validation,
)
from test_app_teacher import record


@pytest.fixture
def original():
    capture = capture_app_text(record())
    return worksheet_from_validation(
        {"request_payload": {"messages": [{}, {"content": capture["request_text"]}]}},
        {"capture": capture, "receipt_sha256": "a" * 64, "capture_sha256": "b" * 64,
         "original_status": "NEEDS_REVIEW", "status": "NEEDS_REVIEW"})


def _edit(sheet):
    change = deepcopy(correction_template(sheet))
    change.update(editor="fixture", reason="test edit")
    change["answer"]["tasks"][0]["duration_seconds"] = 45
    return change


def _progress(sheet):
    return {"version": "app-teacher-review-progress-1", "reviewer": "fixture",
            "records": [{"receipt_sha256": sheet["receipt_sha256"], "capture_sha256": sheet["capture_sha256"],
                         "rows": [{"field_path": field["field_path"], "value_sha256": field["value_sha256"],
                                   "verdict": "supported", "evidence_quote": "鸡蛋", "note": ""}
                                  for field in sheet["field_reviews"]]}]}


def test_correction_requires_fresh_review_and_signoff(original):
    original_copy = deepcopy(original)
    change = _edit(original)
    sheet = corrected_worksheet(original, change)
    assert original == original_copy and sheet["raw_answer"] == original["raw_answer"]
    assert sheet["correction"]["changes"] == [{"path": "tasks[0].duration_seconds", "before": 30, "after": 45}]
    assert all(row["verdict"] is None for row in sheet["field_reviews"])
    with pytest.raises(ValueError):
        audit_review_progress(sheet, _progress(original))
    progress = _progress(sheet)
    audit = audit_review_progress(sheet, progress)
    signed = sign_review(sheet, progress, "fixture", confirm_human_review=True,
                         confirm_progress_sha256=audit["progress_sha256"])
    assert signed["correction"]["reason"] == "test edit"
    assert not verify_signoff(sheet, progress, "fixture", signed)["training_eligible"]
    changed = corrected_worksheet(original, {**change, "reason": "new reason"})
    with pytest.raises(ValueError):
        verify_signoff(changed, _progress(changed), "fixture", signed)


def test_refuse_invalid_or_unchanged_corrections(original):
    edit = _edit(original)
    for override in ({"editor": ""}, {"reason": " "}, {"receipt_sha256": "stale"},
                     {"original_capture_sha256": "stale"}, {"answer": {"name_only": True, "name": "蒸蛋"}},
                     {"answer": {}}, {"answer": original["canonical_answer"]}):
        with pytest.raises(ValueError):
            corrected_worksheet(original, {**edit, **override})
    for override in ({"approval_template": None}, {"route_result": "name_only_requires_search"}):
        with pytest.raises(ValueError):
            corrected_worksheet({**original, **override}, edit)
