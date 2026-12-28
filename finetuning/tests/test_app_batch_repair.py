import json

import pytest

from recipe_distillation import app_batch_repair as app
from recipe_distillation.cost_ledger import PersistentBudget
from test_app_teacher import record


def test_only_production_parser_failures_are_eligible():
    assert not app._would_repair('{"ingredients":[null]}')
    assert not app._would_repair("[]")
    assert app._would_repair("{}")
    assert not app._would_repair(record()["response"]["answer_content"])
    assert not app._would_repair('{"name_only":true,"name":"米饭"}')
    assert not app._would_repair('{"name_only":true,"name":""}')


@pytest.mark.parametrize("reject_first", [False, True])
def test_repair_prefix_rejects_missing_claim_and_skips_completed(tmp_path, monkeypatch, reject_first):
    original, repairs = [PersistentBudget(tmp_path / folder / "budget.json", max_calls=2, max_usd="0.02",
                                         max_training_seconds="1", price_usd="0.01")
                         for folder in ("initial", "repairs")]
    plan = {"model": "model", "input_usd_per_million": "1", "output_usd_per_million": "2"}
    records, calls = [], []
    for key in ["a", "b"]:
        source = tmp_path / key
        receipt = {"response": {"answer_content": "{}"}, "attempt_id": key}
        source.write_text(json.dumps(receipt))
        records.append({"receipt": str(source), "receipt_sha256": app.receipt_sha256(receipt),
                        "source_id": key, "source_version": 1, "attempt_id": key,
                        "status": "REJECTED", "budget_state": str(original.path)})
    monkeypatch.setattr(app, "batch_report", lambda *args: {
        "records": records, "counts": {"REJECTED": 2}, "plan_sha256": "demo"})

    def collect(*args, **kwargs):
        attempt = args[2] + "-repair"
        receipt = {"attempt_id": attempt, "reserved_usd": "0.01"}
        if kwargs["allow_paid"]:
            assert kwargs["expected_attempt_id"] == attempt
            calls.append(attempt)
            repairs.reserve(attempt, kind="repair")
            receipt["status"] = "NEEDS_REVIEW"
            if reject_first and args[2] == "a":
                receipt.update(status="REJECTED", validation_error="invalid_teacher_json")
            args[-1].write_text(json.dumps(receipt))
        return receipt

    monkeypatch.setattr(app, "collect", collect)
    monkeypatch.setattr(app, "revalidate_app_receipt", lambda *args, **kwargs: None)

    def invalid(*args):
        raise ValueError("invalid_teacher_json")

    monkeypatch.setattr(app, "verify_app_response", lambda *args, **kwargs: {"http_status": 200})
    monkeypatch.setattr(app, "_capture_completion", invalid)

    def run(limit, paid):
        return app.repair_batch(plan, tmp_path, tmp_path, tmp_path, original, repairs, "model", limit,
                                allow_paid=paid, api_key="fixture")

    assert run(2, False)["eligible"] == 2 and calls == []
    assert run(1, True)["provider_calls"] == 1
    assert run(2, True)["resumed"] == 1
    final = run(2, True)
    assert len(final["worksheet_queue"]) == 2 - int(reject_first)
    assert len(final["rejected"]) == int(reject_first)
    assert calls == ["a-repair", "b-repair"]
    (repairs.path.parent / "a-repair.json").unlink()
    with pytest.raises(ValueError, match="unresolved"):
        run(2, True)
    assert calls == ["a-repair", "b-repair"]


def test_terminal_rejected_repair_is_reported_without_approval(tmp_path, monkeypatch):
    budget = PersistentBudget(tmp_path / "budget", max_calls=1, max_usd="0.01",
                              max_training_seconds="1", price_usd="0.01")
    receipt = {"status": "REJECTED", "validation_error": "invalid_teacher_json"}
    report = {"rejected": [], "worksheet_queue": []}
    seen = []

    def verified(*args, **kwargs):
        seen.append(True)
        return {"http_status": 200, "finish_reason": "stop"}

    def invalid(*args):
        raise ValueError("invalid_teacher_json")

    monkeypatch.setattr(app, "verify_app_response", verified)
    monkeypatch.setattr(app, "_capture_completion", invalid)
    app._record_result(report, receipt, {}, tmp_path, tmp_path, {}, budget, budget)
    assert seen == [True] and report["rejected"] == [{"validation_error": "invalid_teacher_json"}]
    assert report["worksheet_queue"] == []

    def interrupted(*args, **kwargs):
        raise ValueError("incomplete response")

    monkeypatch.setattr(app, "verify_app_response", interrupted)
    with pytest.raises(ValueError, match="incomplete"):
        app._record_result(report, receipt, {}, tmp_path, tmp_path, {}, budget, budget)
