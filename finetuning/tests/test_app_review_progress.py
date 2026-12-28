import pytest

from recipe_distillation.app_teacher_review import audit_review_progress


@pytest.fixture
def review():
    field = {"field_path": "name", "value_sha256": "a" * 64}
    sheet = {"receipt_sha256": "b" * 64, "capture_sha256": "c" * 64,
             "source": {"text": "蒸蛋的做法"}, "field_reviews": [{**field, "estimated": False}],
             "approval_template": {}}
    row = {**field, "verdict": "supported", "evidence_quote": "蒸蛋", "note": ""}
    record = {"receipt_sha256": sheet["receipt_sha256"], "capture_sha256": sheet["capture_sha256"],
              "rows": [row]}
    return sheet, {"version": "app-teacher-review-progress-1", "reviewer": "fixture",
                   "records": [record]}, row


def test_progress_is_never_approval(review):
    sheet, progress, row = review
    report = audit_review_progress(sheet, progress)
    assert report["status"] == "READY_FOR_HUMAN_SIGNOFF"
    assert not report["training_eligible"] and not report["gold_eligible"]
    progress["reviewer"] = " "
    assert audit_review_progress(sheet, progress)["status"] == "PENDING"
    sheet["approval_template"] = None
    assert audit_review_progress(sheet, progress)["status"] == "CONTROLLED_BASELINE_ONLY"


@pytest.mark.parametrize("key", ["receipt_sha256", "capture_sha256", "field_path", "value_sha256", "verdict"])
def test_progress_binds_record_and_fields(review, key):
    sheet, progress, row = review
    target = row if key in row else progress["records"][0]
    target[key] = "d" * 64
    with pytest.raises(ValueError):
        audit_review_progress(sheet, progress)


def test_partial_and_contested(review):
    sheet, progress, row = review
    for verdict in ("unsupported", "unknown", "authorized_estimate"):
        row["verdict"] = verdict
        assert audit_review_progress(sheet, progress)["status"] == "NEEDS_CORRECTION"
    sheet["field_reviews"][0]["estimated"] = True
    assert audit_review_progress(sheet, progress)["status"] == "PENDING"
    row["note"] = "按家庭灶具估算"
    assert audit_review_progress(sheet, progress)["status"] == "READY_FOR_HUMAN_SIGNOFF"
    row.update(verdict="supported", evidence_quote="炒饭")
    assert audit_review_progress(sheet, progress)["status"] == "NEEDS_CORRECTION"
    row["verdict"] = ""
    assert audit_review_progress(sheet, progress)["status"] == "PENDING"
    progress["records"].append(progress["records"][0])
    with pytest.raises(ValueError, match="duplicate"):
        audit_review_progress(sheet, progress)
