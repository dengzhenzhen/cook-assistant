from decimal import Decimal

from recipe_distillation import app_batch as app
from recipe_distillation.cost_ledger import PersistentBudget


def _row(source, title, version=1):
    digest = f"{source}-{version}"
    return {"family_id": source, "source_id": source, "source_version": version, "raw_hash": digest,
            "clean_hash": digest, "normalized_hash": digest, "clean_text": f"# {title}的做法"}


def test_latest_version_and_transitive_historical_exclusions():
    rows = [_row("A", "旧菜名"), _row("A", "新菜名", 2), _row("B", "新 菜名"),
            _row("C", "米饭"), _row("C", "米饭", 2), _row("D", "Ａ蛋"), _row("E", "a蛋")]
    signed = {(row["source_id"], row["source_version"]): row for row in rows}
    cases, counts = app._select(signed, {"name:旧菜名"})
    assert [(case["source_id"], case["source_version"]) for case in cases] == [("C", 2), ("D", 1)]
    assert counts == {"signed_versions": 7, "signed_families": 5, "older_versions": 2,
                      "excluded_families": 2, "duplicate_families": 1}
    assert app._select(dict(reversed(list(signed.items()))), {"name:旧菜名"}) == (cases, counts)


def test_plan_never_authorizes_network_or_writes_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "exclusion_manifest", lambda *args: {"components": [], "proof_sha256": "demo"})
    monkeypatch.setattr(app, "_signed_rows", lambda path: {("A", 1): _row("A", "米饭")})

    def preview(*args, **kwargs):
        assert kwargs["allow_paid"] is False and kwargs["api_key"] == ""
        return {"reserved_usd": "0.03", "request_sha256": "request", "attempt_id": "test"}

    monkeypatch.setattr(app, "collect", preview)
    budget = PersistentBudget(tmp_path / "budget", max_calls=1, max_usd="0.01",
                              max_training_seconds="1", price_usd="0.01")
    report = app.plan_app_batch(tmp_path, tmp_path, tmp_path, "model", budget, Decimal(1), Decimal(2))
    assert report["total_reservation_usd"] == "0.03"
    assert not report["within_new_budget"] and not report["training_eligible"]
    assert report["provider_calls"] == 0 and not list(tmp_path.iterdir())


def test_sequential_prefix_resume_and_fail_closed(tmp_path, monkeypatch):
    import json

    import pytest

    budget = PersistentBudget(tmp_path / "budget", max_calls=2, max_usd="0.02",
                              max_training_seconds="1", price_usd="0.01")
    plan = {"cases": [{"attempt_id": name, "source_id": name, "source_version": 1, "reserved_usd": "0.01"}
                      for name in ("a", "b", "c")]}
    monkeypatch.setattr(app, "plan_app_batch", lambda *args: plan)
    calls = []

    def dispatch(database, proof, source_id, version, model, output, **kwargs):
        assert kwargs["expected_attempt_id"] == source_id
        calls.append(source_id)
        budget.reserve(source_id, usd="0.01", kind="initial")
        receipt = {"attempt_id": source_id, "reserved_usd": "0.01", "status": "NEEDS_REVIEW",
                   "response": {"finish_reason": "stop"}}
        output.write_text(json.dumps(receipt))
        return receipt

    monkeypatch.setattr(app, "collect", dispatch)
    monkeypatch.setattr(app, "_verify_recorded_response", lambda *args: True)

    def run(limit, paid=True, supplied=plan):
        return app.run_app_batch(supplied, tmp_path, tmp_path, tmp_path, "model", budget,
                                 Decimal(1), Decimal(2), limit, allow_paid=paid, api_key="fixture")

    assert run(2, False)["provider_calls"] == 0 and not list(tmp_path.iterdir())
    with pytest.raises(ValueError, match="plan changed"):
        run(1, supplied={"cases": []})
    with pytest.raises(ValueError, match="budget"):
        run(3)
    assert run(1)["provider_calls"] == 1
    assert run(2)["resumed"] == 1
    assert run(2)["provider_calls"] == 0
    assert calls == ["a", "b"]
    (tmp_path / "a.json").unlink()
    with pytest.raises(ValueError, match="no receipt"):
        run(2)
    assert calls == ["a", "b"]


def test_batch_stops_on_transport_failure(tmp_path, monkeypatch):
    import pytest

    budget = PersistentBudget(tmp_path / "budget", max_calls=2, max_usd="0.02",
                              max_training_seconds="1", price_usd="0.01")
    plan = {"cases": [{"attempt_id": name, "source_id": name, "source_version": 1, "reserved_usd": "0.01"}
                      for name in ("a", "b")]}
    monkeypatch.setattr(app, "plan_app_batch", lambda *args: plan)
    calls = []

    def fail(*args, **kwargs):
        calls.append(kwargs["expected_attempt_id"])
        return {"status": "REJECTED", "response": {"failure": "provider_transport_error"}}

    monkeypatch.setattr(app, "collect", fail)
    with pytest.raises(ValueError, match="provider"):
        app.run_app_batch(plan, tmp_path, tmp_path, tmp_path, "model", budget,
                          Decimal(1), Decimal(2), 2, allow_paid=True, api_key="fixture")
    assert calls == ["a"]
