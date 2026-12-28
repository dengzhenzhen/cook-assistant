"""Independent synthetic T21 monitor checks; no live release or traffic."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from service.rollout_monitor import RolloutStore, recipe_digest

RELEASE = "a" * 64
PRIOR = "b" * 64
PRINCIPAL = "c" * 64
SOURCE = "d" * 64


def _event(request_id, arm, *, outcome="success", auto_pass=True, **extra):
    return {"event_id": f"{request_id}_{arm}", "request_id": request_id, "arm": arm,
            "outcome": outcome, "auto_pass": auto_pass, "fallback": False, **extra}


def _assign(store, request_id):
    return store.assign(request_id=request_id, principal_hash=PRINCIPAL, source_hash=SOURCE,
                        mode="extract_text", source_class="full_text")


def _policy(**overrides):
    return {"version": "t21-guard-1", "scope": "SIMULATED_FIXTURE",
            "target_profile_sha256": "e" * 64, "min_terminal": 1,
            "min_auto_pass_rate": 0, "max_fallback_rate": 1,
            "max_timeout_rate": 1, "max_p95_end_to_end_ms": 100000,
            **overrides}


def test_simulated_state_restarts_stably_and_live_cannot_initialize(tmp_path):
    path = tmp_path / "rollout.sqlite"
    store = RolloutStore(path)
    try:
        for scope in ("LIVE", "target_candidate", ""):
            with pytest.raises(ValueError, match="LIVE rollout blocked"):
                store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR,
                                 phase="shadow", scope=scope)
        state = store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR,
                                 phase="shadow")
        assert state["scope"] == "SIMULATED" and state["canary_percent"] == 0
        first = _assign(store, "request1")
        assert first["visible_arm"] == "control"
        assert _assign(store, "request1") == first
    finally:
        store.close()
    reopened = RolloutStore(path)
    try:
        assert _assign(reopened, "request1") == first
        with pytest.raises(ValueError, match="already initialized"):
            reopened.initialize(release_sha=RELEASE, prior_release_sha=PRIOR,
                                phase="shadow")
    finally:
        reopened.close()


def test_shadow_missing_timeout_and_unknown_cost_keep_denominators(tmp_path):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    try:
        store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
        store.configure_guard(_policy())
        for request_id in ("ok", "timeout", "missing"):
            _assign(store, request_id)
        store.record(_event("ok", "control", api_cash_usd="0.001",
                            end_to_end_ms=20.0))
        store.record(_event("ok", "shadow_local", local_estimate_usd="0.002"))
        store.record(_event("timeout", "control", outcome="timeout", auto_pass=False,
                            error_code="timeout", api_cash_usd=None))
        report = store.report()
        assert report["eligible"] == 3 and report["visible_terminal"] == 2
        assert report["visible_missing"] == 1
        assert report["automatic_pass"] == 1
        assert report["automatic_pass_rate"] == 1 / 3
        assert report["shadow_assigned"] == 3 and report["shadow_missing"] == 2
        assert report["cost"]["visible"]["api_cash_usd"] == "0.001"
        assert report["cost"]["visible"]["api_cash_unknown"] == 1
        assert report["cost"]["shadow"]["local_estimate_usd"] == "0.002"
        assert report["timings"]["end_to_end_ms"]["n"] == 1
        with pytest.raises(ValueError, match="paired shadow"):
            store.promote(canary_percent=5)
    finally:
        store.close()


def test_rollback_is_idempotent_and_replay_detects_mutated_event(tmp_path):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    try:
        store.initialize(release_sha=RELEASE, prior_release_sha=None, phase="shadow")
        _assign(store, "request1")
        before = store.report()
        receipt = store.rollback(receipt_id="rollback1", reason="model_load_failure")
        assert receipt["next_route"] == "manual"
        assert receipt["cancelled_visible_requests"] == 1
        assert store.rollback(receipt_id="rollback1", reason="model_load_failure") == receipt
        assert store.report()["outcome_counts"]["cancelled"] == 1
        assert store.report()["raw_sha256"] != before["raw_sha256"]
        with pytest.raises(ValueError, match="another reason"):
            store.rollback(receipt_id="rollback1", reason="manual")
        with pytest.raises(ValueError, match="stopped"):
            _assign(store, "request2")
        frozen = store.report()
        report_file = tmp_path / "report.json"
        report_file.write_text(json.dumps(frozen))
        command = [sys.executable, str(Path(__file__).resolve().parents[2] /
                    "backend/scripts/rollout_monitor.py"), "--database", str(store.database),
                   "verify", "--report", str(report_file)]
        assert subprocess.run(command, capture_output=True, text=True, check=False).returncode == 0
        stored = store.db.execute("SELECT payload_json FROM rollout_events").fetchone()[0]
        tampered = {**json.loads(stored), "auto_pass": True}
        store.db.execute("UPDATE rollout_events SET payload_json=?", (json.dumps(tampered),))
        assert store.report() != frozen
        replay = subprocess.run(command, capture_output=True, text=True, check=False)
        assert replay.returncode != 0 and "no longer matches" in replay.stderr
    finally:
        store.close()


def test_event_labels_reject_private_recipe_text(tmp_path):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    try:
        store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
        assignment = _assign(store, "request1")
        with pytest.raises(ValueError, match="redacted|opaque|label"):
            store.record(_event("request1", "control", job_id="我家私房菜：鸡蛋2个，手机号13800000000"))
        with pytest.raises(ValueError, match="redacted|opaque|label"):
            store.record(_event("request1", "control", source_id="私房菜原文鸡蛋2个"))
        with pytest.raises(ValueError, match="assigned request"):
            store.record(_event("request1", "control",
                                job_id="00000000-0000-4000-8000-000000000000"))
        with pytest.raises(ValueError, match="redacted|opaque|label"):
            store.record(_event("request1", "control", mode="任意原文"))
        with pytest.raises(ValueError, match="redacted|opaque|label"):
            store.record(_event("request1", "control", source_class="任意原文"))
        saved = store.record(_event("request1", "control",
                                    job_id=assignment["request_id"], source_id="e" * 64,
                                    mode="extract_text",
                                    source_class="full_text"))
        assert saved["job_id"] == assignment["request_id"]
        assert saved["source_id"] == "e" * 64
        assert store.report()["visible_terminal"] == 1
    finally:
        store.close()


def test_private_ids_are_hashed_and_old_simulation_state_is_rejected(tmp_path):
    path = tmp_path / "rollout.sqlite"
    store = RolloutStore(path)
    private = "MyPrivateRecipeAndPhone1234567890"
    try:
        store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
        assignment = _assign(store, private)
        assert assignment["request_id"] != private
        assert _assign(store, private) == assignment
        recorded = store.record({**_event(private, "control"), "event_id": private})
        assert recorded["request_id"] == assignment["request_id"]
        assert recorded["event_id"] == assignment["request_id"] + "_control"
        with pytest.raises(ValueError, match="rollback receipt and reason"):
            store.rollback(receipt_id=private, reason=private)
        assert store.report()["phase"] == "shadow"
        receipt = store.rollback(receipt_id=private, reason="manual")
        assert receipt["receipt_id"] != private
        assert private not in "\n".join(store.db.iterdump())
        store.db.execute("UPDATE rollout_state SET version='t21-rollout-1'")
    finally:
        store.close()
    old = RolloutStore(path)
    try:
        with pytest.raises(ValueError, match="state version differs"):
            old.report()
    finally:
        old.close()


def test_correction_revision_race_is_serialized_and_later_edit_is_conservatively_rejected(
        tmp_path):
    path = tmp_path / "rollout.sqlite"
    first = RolloutStore(path)
    second = RolloutStore(path)
    recipe_id = "00000000-0000-4000-8000-000000000001"
    original = recipe_digest({"name": "自编"})
    edited_a = recipe_digest({"name": "自编一"})
    edited_b = recipe_digest({"name": "自编二"})
    try:
        first.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
        _assign(first, "request1")
        first.record(_event("request1", "control", recipe_id=recipe_id,
                            recipe_sha256=original))
        accepted = first.submit_correction(request_id="request1", recipe_id=recipe_id,
            original_sha256=original, corrected_sha256=edited_a, changed_fields=["name"])
        with pytest.raises(ValueError, match="later correction"):
            second.submit_correction(request_id="request1", recipe_id=recipe_id,
                original_sha256=original, corrected_sha256=edited_b,
                changed_fields=["name"])
        first.rollback(receipt_id="rollback1", reason="manual")
        with pytest.raises(ValueError, match="later correction"):
            second.submit_correction(request_id="request1", recipe_id=recipe_id,
                original_sha256=edited_a, corrected_sha256=edited_b,
                changed_fields=["name"])
        assert accepted["release_sha"] == RELEASE
        assert accepted["review_status"] == "pending_human_review"
        assert accepted["training_eligible"] == 0
        assert first.report()["correction_candidates"] == 1
        assert first.report()["correction_rate"] is None
    finally:
        second.close()
        first.close()


@pytest.mark.parametrize("old_version", ["t21-rollout-2", "t21-rollout-4"])
def test_old_rollout_state_rejects_correction_write(tmp_path, old_version):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    recipe_id = "00000000-0000-4000-8000-000000000001"
    original = recipe_digest({"name": "自编"})
    try:
        store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
        _assign(store, "request1")
        store.record(_event("request1", "control", recipe_id=recipe_id,
                            recipe_sha256=original))
        store.db.execute("UPDATE rollout_state SET version=?", (old_version,))
        with pytest.raises(ValueError, match="state version differs"):
            store.submit_correction(request_id="request1", recipe_id=recipe_id,
                original_sha256=original,
                corrected_sha256=recipe_digest({"name": "已改"}),
                changed_fields=["name"])
        assert store.db.execute("SELECT COUNT(*) FROM correction_candidates").fetchone()[0] == 0
    finally:
        store.close()


def _canary_store(tmp_path, **policy_overrides):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
    store.configure_guard(_policy(**policy_overrides))
    _assign(store, "shadow1")
    store.record(_event("shadow1", "control"))
    store.record(_event("shadow1", "shadow_local"))
    store.promote(canary_percent=10)
    return store


def _principal_for_arm(arm):
    for index in range(1000):
        principal = hashlib.sha256(f"synthetic-{index}".encode()).hexdigest()
        bucket = int(hashlib.sha256((RELEASE + principal).encode()).hexdigest(), 16) % 100
        if (bucket < 10) == (arm == "local"):
            return principal
    raise AssertionError("no synthetic rollout bucket")


def test_frozen_guard_and_cross_connection_critical_stop_are_atomic(tmp_path):
    store = RolloutStore(tmp_path / "rollout.sqlite")
    second = RolloutStore(tmp_path / "rollout.sqlite")
    try:
        store.initialize(release_sha=RELEASE, prior_release_sha=PRIOR, phase="shadow")
        first = store.configure_guard(_policy(min_terminal=30))
        assert store.configure_guard(_policy(min_terminal=30)) == first
        with pytest.raises(ValueError, match="immutable"):
            second.configure_guard(_policy(min_terminal=1))
        with pytest.raises(ValueError, match="rate target"):
            second.configure_guard(_policy(min_auto_pass_rate=float("nan")))
        _assign(store, "shadow1")
        store.record(_event("shadow1", "control"))
        store.record(_event("shadow1", "shadow_local"))
        store.promote(canary_percent=10)
        store.assign(request_id="local1", principal_hash=_principal_for_arm("local"),
                     source_hash=SOURCE, mode="extract_text", source_class="full_text")
        store.assign(request_id="control1", principal_hash=_principal_for_arm("control"),
                     source_hash=SOURCE, mode="extract_text", source_class="full_text")
        event = _event("local1", "local", outcome="failure", auto_pass=False,
                       error_code="critical_dependency", critical_dependency_error=True)
        store.record(event)
        report = second.report()
        assert report["phase"] == "rolled_back"
        assert report["state"]["stop_reason"] == "critical_dependency"
        assert report["outcome_counts"]["cancelled"] == 1
        assert report["visible_terminal"] == report["eligible"] == 3
        with pytest.raises(ValueError, match="stopped"):
            second.assign(request_id="after", principal_hash=_principal_for_arm("local"),
                          source_hash=SOURCE, mode="extract_text", source_class="full_text")
    finally:
        second.close()
        store.close()


def test_canary_guard_fails_if_local_arm_has_zero_passes_despite_control_success(tmp_path):
    store = _canary_store(tmp_path, min_terminal=10, min_auto_pass_rate=0.8)
    try:
        store.assign(request_id="local1", principal_hash=_principal_for_arm("local"),
                     source_hash=SOURCE, mode="extract_text", source_class="full_text")
        store.record(_event("local1", "local", outcome="failure", auto_pass=False,
                            error_code="validation_failed", end_to_end_ms=20.0))
        for index in range(9):
            request_id = f"control{index}"
            store.assign(request_id=request_id, principal_hash=_principal_for_arm("control"),
                         source_hash=SOURCE, mode="extract_text", source_class="full_text")
            store.record(_event(request_id, "control", end_to_end_ms=20.0))
        report = store.report()
        assert report["phase"] == "rolled_back"
        assert report["candidate_gate"]["assigned_local"] == 1
        assert report["candidate_gate"]["automatic_pass_rate_local"] == 0
        assert report["automatic_pass_rate"] == 10 / 11
    finally:
        store.close()


def test_canary_guard_does_not_pass_without_observed_latency(tmp_path):
    store = _canary_store(tmp_path, min_terminal=1, max_p95_end_to_end_ms=1)
    try:
        store.assign(request_id="local1", principal_hash=_principal_for_arm("local"),
                     source_hash=SOURCE, mode="extract_text", source_class="full_text")
        store.record(_event("local1", "local"))
        report = store.report()
        assert report["phase"] == "rolled_back"
        assert report["state"]["stop_reason"] == "missing_latency"
        assert report["candidate_gate"]["latency_missing_local"] == 1
    finally:
        store.close()


def test_retried_identical_terminal_is_idempotent_after_guard_stops(tmp_path):
    store = _canary_store(tmp_path, min_terminal=1, max_p95_end_to_end_ms=1)
    try:
        store.assign(request_id="local1", principal_hash=_principal_for_arm("local"),
                     source_hash=SOURCE, mode="extract_text", source_class="full_text")
        event = _event("local1", "local", end_to_end_ms=10.0)
        first = store.record(event)
        assert store.report()["phase"] == "rolled_back"
        assert store.record(event) == first
        assert store.report()["outcome_counts"]["success"] == 2
        with pytest.raises(ValueError, match="different result"):
            store.record({**event, "end_to_end_ms": 11.0})
    finally:
        store.close()
