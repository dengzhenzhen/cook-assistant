import pytest

from recipe_distillation.app_quote_drafts import _quotes, draft_progress
from recipe_distillation.app_teacher import _sha
from recipe_distillation.app_teacher_live import _json
from recipe_distillation.app_teacher_review import audit_review_progress


@pytest.mark.parametrize("source", ["红糖2克", "糖精2克", "糖约2克", "糖2克左右", "糖2克至3克",
                                    "糖2克/份", "糖2克 / 份", "糖2克 或 3克", "糖2克（至3克）",
                                    "糖2克 ( 或者 3克 )", "糖2克拉", "白糖2克 糖", "2克糖精", "糖12克"])
def test_no_clipped_or_misattributed_amount(source):
    assert not _quotes({"name": "糖", "quantity": "2", "unit": "克"}, [source])[1]


@pytest.mark.parametrize("text, quote", [("放入糖 2 克。", "糖 2 克"), ("- 2克糖", "2克糖")])
def test_exact_literal_quote(text, quote):
    assert _quotes({"name": "糖", "quantity": "2", "unit": "克"}, [text]) == (quote, quote)


def test_draft_never_decides_or_overwrites_review():
    ingredient = {"name": "糖", "quantity": "2", "unit": "克"}
    fields = [{"field_path": f"ingredients[0].{key}", "value": value, "value_sha256": _sha(_json(value)),
               "estimated": key == "quantity"} for key, value in ingredient.items()]
    sheet = {"version": "app-teacher-review-worksheet-1", "status": "UNREVIEWED_TEMPLATE",
             "training_eligible": False, "receipt_sha256": "a" * 64, "capture_sha256": "b" * 64,
             "source": {"text": "糖2克"}, "canonical_answer": {"ingredients": [ingredient]},
             "field_reviews": fields, "approval_template": {}}
    draft = draft_progress([sheet])
    rows = draft["records"][0]["rows"]
    assert not rows[1]["evidence_quote"] and rows[0]["evidence_quote"] == "糖2克"
    assert all(not row["verdict"] for row in rows)
    assert audit_review_progress(sheet, draft)["status"] == "PENDING"
    sheet["field_reviews"][0]["note"] = "已核"
    with pytest.raises(ValueError, match="already"):
        draft_progress([sheet])
