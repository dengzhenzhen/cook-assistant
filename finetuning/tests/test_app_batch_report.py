import json

import pytest

from recipe_distillation import app_batch_report as report
from recipe_distillation.cost_ledger import PersistentBudget


def test_report_prefix_with_failures_and_partial_reservations(tmp_path, monkeypatch):
    budget = PersistentBudget(tmp_path / "budget-state.json", max_calls=5, max_usd="1",
                              max_training_seconds="1", price_usd="0.01")
    plan = {"cases": [], "model": "model", "input_usd_per_million": "1", "output_usd_per_million": "2"}
    monkeypatch.setattr(report, "plan_app_batch", lambda *args: plan)
    monkeypatch.setattr(report, "revalidate_app_receipt", lambda *args, **kwargs: {"capture_sha256": "hash"})
    monkeypatch.setattr(report, "_verify_recorded_response", lambda *args: None)
    for status in ("NEEDS_REVIEW", "REJECTED", "PROVIDER_FAILURE", "UNRESOLVED_RESERVATION", "NOT_STARTED"):
        payload = {"request": status}
        case = {"attempt_id": status, "source_id": status, "source_version": 1, "family_id": status,
                "reserved_usd": "0.01", "request_sha256": report._sha(report._json(payload))}
        plan["cases"].append(case)
        if status == "NOT_STARTED":
            continue
        budget.reserve(status, kind="initial")
        if status == "UNRESOLVED_RESERVATION":
            continue
        response = {"finish_reason": "stop", "usage": {"prompt_tokens": 2, "completion_tokens": 1,
                                                        "total_tokens": 3}}
        if status == "PROVIDER_FAILURE":
            response = {"failure": "provider_transport_error"}
        receipt = {**case, "capture_mode": "HTTPS", "status": status, "request_payload": payload,
                   "response": response}
        (tmp_path / (status + ".json")).write_text(json.dumps(receipt))
        archived = report._finalized_path(budget.path, status)
        archived.parent.mkdir(exist_ok=True)
        archived.write_text(json.dumps({"version": report.RECEIPT_VERSION, "capture_mode": "HTTPS",
                                        "attempt_id": status, "receipt_sha256": report.receipt_sha256(receipt)}))

    def read():
        return report.batch_report(plan, tmp_path, tmp_path, tmp_path, budget)

    result = read()
    assert len(result["counts"]) == 5 and result["usage_records"] == 2
    assert result["usage"]["total_tokens"] == 6 and result["reserved_usd"] == "0.04"
    assert len(result["worksheet_queue"]) == 1
    assert result["worksheet_queue"][0]["receipt"].endswith("/NEEDS_REVIEW.json")
    assert not result["training_eligible"] and not result["gold_eligible"]
    (tmp_path / "NEEDS_REVIEW.json").write_text("{}")
    with pytest.raises(ValueError, match="finalized"):
        read()
