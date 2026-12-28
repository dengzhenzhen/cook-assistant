"""T21 self-authored offline controller fixtures; no real traffic or release."""

import hashlib

import pytest
from service.rollout_monitor import RolloutStore, recipe_digest

RELEASE = "a" * 64
PRIOR = "b" * 64
PRINCIPAL = "c" * 64
SOURCE = "d" * 64


def _policy(**overrides):
    return {"version": "t21-guard-1", "scope": "SIMULATED_FIXTURE",
            "target_profile_sha256": "e" * 64, "min_terminal": 1,
            "min_auto_pass_rate": 0.5, "max_fallback_rate": 0.5,
            "max_timeout_rate": 0.5, "max_p95_end_to_end_ms": 1000,
            **overrides}


def _store(tmp_path):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
    store.configure_guard(_policy())
    return store


def _event(request_id, arm, *, outcome="success", auto_pass=True, **extra):
    return {"event_id": request_id + "_" + arm, "request_id": request_id,
            "arm": arm, "outcome": outcome, "auto_pass": auto_pass,
            "fallback": False, "end_to_end_ms": 120.0, **extra}


def test_shadow_pair_is_hidden_and_costs_have_independent_denominators(tmp_path):
    store = _store(tmp_path)
    try:
        assigned = store.assign(request_id="request1", principal_hash=PRINCIPAL,
                                source_hash=SOURCE, mode="extract_text",
                                source_class="full_text")
        assert assigned["visible_arm"] == "control"
        assert store.assign(request_id="request1", principal_hash=PRINCIPAL,
                            source_hash=SOURCE, mode="extract_text",
                            source_class="full_text") == assigned
        store.record(_event("request1", "control", api_cash_usd="0.001"))
        store.record(_event("request1", "shadow_local", local_estimate_usd="0.002"))
        report = store.report()
        assert report["eligible"] == 1
        assert report["shadow_assigned"] == report["shadow_terminal"] == 1
        assert report["automatic_pass_rate"] == 1
        assert report["cost"]["visible"]["api_cash_usd"] == "0.001"
        assert report["cost"]["shadow"]["local_estimate_usd"] == "0.002"
        assert report["cost"]["visible"]["local_cost_unknown"] == 1
        assert report["status"] == "SIMULATED_NOT_RELEASE_ACCEPTANCE"
        with pytest.raises(ValueError, match="raw/private"):
            store.record({**_event("request1", "shadow_local"), "raw_text": "private"})
        with pytest.raises(ValueError, match="redacted event label"):
            store.record({**_event("request1", "shadow_local"),
                          "job_id": "我家私房菜：鸡蛋2个，手机号13800000000"})
        with pytest.raises(ValueError, match="redacted event label"):
            store.record({**_event("request1", "shadow_local"),
                          "source_id": "私房菜原文鸡蛋2个"})
        with pytest.raises(ValueError, match="assigned request"):
            store.record({**_event("request1", "shadow_local"),
                          "job_id": "00000000-0000-4000-8000-000000000000"})
        with pytest.raises(ValueError, match="different input"):
            store.assign(request_id="request1", principal_hash=PRINCIPAL,
                         source_hash="e" * 64, mode="extract_text", source_class="full_text")
    finally:
        store.close()


def test_canary_requires_paired_shadow_and_rollback_counts_pending(tmp_path):
    store = _store(tmp_path)
    try:
        store.assign(request_id="shadow1", principal_hash=PRINCIPAL, source_hash=SOURCE,
                     mode="retrieve_by_name", source_class="name_only")
        store.record(_event("shadow1", "control"))
        with pytest.raises(ValueError, match="paired shadow"):
            store.promote(canary_percent=5)
        store.record(_event("shadow1", "shadow_local"))
        state = store.promote(canary_percent=10)
        assert state["phase"] == "canary" and state["generation"] == 2
        with pytest.raises(ValueError, match="prior-phase"):
            store.assign(request_id="shadow1", principal_hash=PRINCIPAL, source_hash=SOURCE,
                         mode="retrieve_by_name", source_class="name_only")
        principal = next(hashlib.sha256(str(i).encode()).hexdigest() for i in range(1000)
                         if int(hashlib.sha256((RELEASE + hashlib.sha256(str(i).encode()).hexdigest()
                                                ).encode()).hexdigest(), 16) % 100 < 10)
        canary = store.assign(request_id="canary1", principal_hash=principal, source_hash=SOURCE,
                              mode="extract_text", source_class="full_text")
        assert canary["visible_arm"] == "local"
        before = store.report()
        assert before["eligible"] == 2 and before["visible_missing"] == 1
        receipt = store.rollback(receipt_id="rollback1", reason="threshold_breach")
        assert receipt["next_route"] == PRIOR
        assert receipt["cancelled_visible_requests"] == 1
        assert store.rollback(receipt_id="rollback1", reason="threshold_breach") == receipt
        after = store.report()
        assert after["outcome_counts"]["cancelled"] == 1
        assert after["automatic_pass_rate"] == .5
        with pytest.raises(ValueError, match="stopped"):
            store.assign(request_id="new", principal_hash=PRINCIPAL, source_hash=SOURCE,
                         mode="extract_text", source_class="full_text")
        with pytest.raises(ValueError, match="stopped"):
            store.record(_event("canary1", "local"))
    finally:
        store.close()


def test_live_activation_and_invalid_telemetry_fail_closed(tmp_path):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    try:
        with pytest.raises(ValueError, match="LIVE rollout blocked"):
            store.initialize(release_sha=RELEASE, prior_release_sha=None,
                             phase="shadow", scope="LIVE")
        store.initialize(release_sha=RELEASE, prior_release_sha=None, phase="shadow")
        store.assign(request_id="case", principal_hash=PRINCIPAL, source_hash=SOURCE,
                     mode="extract_text", source_class="full_text")
        with pytest.raises(ValueError, match="finite"):
            store.record(_event("case", "control", end_to_end_ms=float("nan")))
        with pytest.raises(ValueError, match="contradict"):
            store.record(_event("case", "control", outcome="timeout", auto_pass=True,
                                error_code="timeout"))
        report = store.report()
        assert report["automatic_pass_rate"] == 0
        assert report["visible_missing"] == 1
    finally:
        store.close()


def test_short_private_labels_are_hashed_or_rejected_before_persistence(tmp_path):
    store = _store(tmp_path)
    try:
        private_id = "MyPrivateRecipeAndPhone1234567890"
        assignment = store.assign(request_id=private_id, principal_hash=PRINCIPAL,
                                  source_hash=SOURCE, mode="extract_text",
                                  source_class="full_text")
        assert assignment["request_id"] != private_id
        with pytest.raises(ValueError, match="redacted event label"):
            store.record({**_event(private_id, "control"), "source_id": private_id})
        with pytest.raises(ValueError, match="redacted event label"):
            store.record({**_event(private_id, "control"), "job_id": private_id})
        event = store.record({**_event(private_id, "control"), "event_id": private_id})
        assert event["request_id"] == assignment["request_id"]
        assert private_id not in str(store.report())
        receipt = store.rollback(receipt_id=private_id, reason="manual")
        assert receipt["receipt_id"] != private_id
        with pytest.raises(ValueError, match="rollback receipt"):
            store.rollback(receipt_id="other", reason=private_id)
    finally:
        store.close()


def test_correction_queue_binds_saved_draft_revision_and_remains_unreviewed(tmp_path):
    store = _store(tmp_path)
    recipe_id = "00000000-0000-4000-8000-000000000001"
    original = recipe_digest({"name": "自编"})
    corrected = recipe_digest({"name": "自编已改"})
    try:
        store.assign(request_id="request1", principal_hash=PRINCIPAL,
                     source_hash=SOURCE, mode="extract_text", source_class="full_text")
        store.record(_event("request1", "control", recipe_id=recipe_id,
                            recipe_sha256=original))
        with pytest.raises(ValueError, match="revision"):
            store.submit_correction(request_id="request1", recipe_id=recipe_id,
                                    original_sha256="0" * 64, corrected_sha256=corrected,
                                    changed_fields=["name"])
        candidate = store.submit_correction(request_id="request1", recipe_id=recipe_id,
                                            original_sha256=original,
                                            corrected_sha256=corrected,
                                            changed_fields=["name"])
        assert candidate["review_status"] == "pending_human_review"
        assert candidate["training_eligible"] == 0
        assert store.submit_correction(request_id="request1", recipe_id=recipe_id,
                                       original_sha256=original,
                                       corrected_sha256=corrected,
                                       changed_fields=["name"]) == candidate
        report = store.report()
        assert report["correction_candidates"] == 1
        assert report["correction_rate"] is None
        assert "自编" not in str(report)
    finally:
        store.close()


def test_old_rollout_state_rejects_direct_correction_write(tmp_path):
    store = _store(tmp_path)
    recipe_id = "00000000-0000-4000-8000-000000000001"
    original = recipe_digest({"name": "自编"})
    corrected = recipe_digest({"name": "自编改"})
    try:
        store.assign(request_id="request1", principal_hash=PRINCIPAL,
                     source_hash=SOURCE, mode="extract_text", source_class="full_text")
        store.record(_event("request1", "control", recipe_id=recipe_id,
                            recipe_sha256=original))
        store.db.execute("UPDATE rollout_state SET version='t21-rollout-2' WHERE id=1")
        with pytest.raises(ValueError, match="version differs"):
            store.submit_correction(request_id="request1", recipe_id=recipe_id,
                                    original_sha256=original, corrected_sha256=corrected,
                                    changed_fields=["name"])
        assert store.db.execute("SELECT COUNT(*) FROM correction_candidates").fetchone()[0] == 0
    finally:
        store.close()


def _canary_store(tmp_path, **policy_overrides):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
    store.configure_guard(_policy(**policy_overrides))
    store.assign(request_id="shadow1", principal_hash=PRINCIPAL,
                 source_hash=SOURCE, mode="extract_text", source_class="full_text")
    store.record(_event("shadow1", "control"))
    store.record(_event("shadow1", "shadow_local"))
    store.promote(canary_percent=10)
    principal = next(hashlib.sha256(str(i).encode()).hexdigest() for i in range(1000)
                     if int(hashlib.sha256((RELEASE + hashlib.sha256(str(i).encode()).hexdigest()
                                            ).encode()).hexdigest(), 16) % 100 < 10)
    store.assign(request_id="canary1", principal_hash=principal, source_hash=SOURCE,
                 mode="extract_text", source_class="full_text")
    return store


def test_canary_latency_breach_stops_new_assignments_atomically(tmp_path):
    store = _canary_store(tmp_path, max_p95_end_to_end_ms=100)
    try:
        store.record(_event("canary1", "local", end_to_end_ms=500))
        report = store.report()
        assert report["phase"] == "rolled_back"
        assert report["state"]["stop_reason"] == "latency_breach"
        assert report["visible_terminal"] == report["eligible"] == 2
        with pytest.raises(ValueError, match="stopped"):
            store.assign(request_id="canary2", principal_hash=PRINCIPAL,
                         source_hash=SOURCE, mode="extract_text", source_class="full_text")
    finally:
        store.close()


def test_critical_error_stops_before_minimum_sample_and_guard_is_immutable(tmp_path):
    store = _canary_store(tmp_path, min_terminal=30)
    try:
        with pytest.raises(ValueError, match="before any shadow"):
            store.configure_guard(_policy(min_terminal=1))
        store.record(_event("canary1", "local", outcome="failure", auto_pass=False,
                            error_code="critical_dependency",
                            critical_dependency_error=True))
        assert store.report()["state"]["stop_reason"] == "critical_dependency"
    finally:
        store.close()


def test_canary_auto_pass_floor_counts_all_assigned_requests(tmp_path):
    store = _canary_store(tmp_path, min_auto_pass_rate=.75,
                          max_p95_end_to_end_ms=1000)
    try:
        store.record(_event("canary1", "local", outcome="failure", auto_pass=False,
                            error_code="validation_failed"))
        report = store.report()
        assert report["automatic_pass"] == 1
        assert report["eligible"] == 2
        assert report["state"]["stop_reason"] == "threshold_breach"
    finally:
        store.close()


def test_guard_rejects_nonfinite_targets_before_any_assignment(tmp_path):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    try:
        store.initialize(release_sha=RELEASE, prior_release_sha=None, phase="shadow")
        with pytest.raises(ValueError, match="rate target"):
            store.configure_guard(_policy(min_auto_pass_rate=float("nan")))
        with pytest.raises(ValueError, match="latency target"):
            store.configure_guard(_policy(max_p95_end_to_end_ms=float("inf")))
        with pytest.raises(ValueError, match="frozen"):
            store.promote(canary_percent=5)
    finally:
        store.close()


def test_local_candidate_gate_cannot_be_masked_by_control_success(tmp_path):
    store = _canary_store(tmp_path, min_terminal=10, min_auto_pass_rate=.8)
    try:
        store.record(_event("canary1", "local", outcome="failure", auto_pass=False,
                            error_code="validation_failed"))
        for index in range(9):
            request_id = f"control{index}"
            store.assign(request_id=request_id, principal_hash=PRINCIPAL,
                         source_hash=SOURCE, mode="extract_text", source_class="full_text")
            store.record(_event(request_id, "control"))
        report = store.report()
        assert report["phase"] == "rolled_back"
        assert report["candidate_gate"]["automatic_pass_rate_local"] == 0
        assert report["automatic_pass_rate"] > .8
    finally:
        store.close()


def test_missing_candidate_latency_stops_and_identical_retry_is_idempotent(tmp_path):
    store = _canary_store(tmp_path, max_p95_end_to_end_ms=1)
    try:
        event = _event("canary1", "local", end_to_end_ms=None)
        first = store.record(event)
        report = store.report()
        assert report["state"]["stop_reason"] == "missing_latency"
        assert report["candidate_gate"]["latency_missing_local"] == 1
        assert store.record(event) == first
        with pytest.raises(ValueError, match="different result"):
            store.record({**event, "end_to_end_ms": 10})
    finally:
        store.close()
