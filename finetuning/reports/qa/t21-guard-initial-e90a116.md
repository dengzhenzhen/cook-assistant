# T21 simulated auto-stop fixed-version independent QA

Fixed DEV commit `e90a116fccf77e0959dac90276917e60c37642eb`, integrated in QA as `b918615`. This is a **simulation-only** guard. All profile SHA values, traffic and terminal events below are self-authored; no T01 target, real canary, paid provider or model inference was used.

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t21_rollout_qa.py finetuning/tests/qa/test_t21_service_qa.py backend/tests/test_rollout_monitor.py backend/tests/test_rollout_service.py` → **27 passed, 5 strict xfailed, exit 0**. QA-owned Ruff 0.14.5 → **passed**. Two xfails are the pre-existing T21-CORRECTION-QA-001/002, unchanged in this fixed version; three are new guard counterexamples. One Starlette TestClient deprecation warning remains.

## Passed control flow

- The synthetic policy must have the explicit `SIMULATED_FIXTURE` scope, target profile digest and finite bounded rates/latency. Repeating identical policy bytes is idempotent before assignments; changing the policy is refused. A guard must be frozen before shadow promotion. The QA API fixture was updated to the actual new producer format without weakening shadow/cache/release assertions.
- A `critical_dependency_error` on the local canary arm causes rollback immediately, even when the frozen `min_terminal=30` is unmet. A second SQLite connection observes `rolled_back` and refuses another assignment; a pending control request receives one cancelled terminal event. The report retains eligible/terminal counts. These are serialized SQLite events, not a production traffic race or real threshold validation.

## Open guard defects

**T21-GUARD-QA-001 / P1 — control successes mask complete local-canary failure.** Freeze `min_terminal=10`, `min_auto_pass_rate=0.8`, assign one local and nine control canary requests. Record the local request as `validation_failed`, then nine control successes. Actual guard remains in `canary` because it divides nine successes by all ten assignments. The candidate local arm is 0/1, yet is not stopped. Expected: candidate safety/auto-pass gate evaluates the local arm separately (and reports its denominator) so control traffic cannot make a failing candidate appear to pass. Strict xfail `test_canary_guard_fails_if_local_arm_has_zero_passes_despite_control_success`.

**T21-GUARD-QA-002 / P1 — missing timing bypasses the latency gate.** Freeze `max_p95_end_to_end_ms=1`, record a local canary success with no `end_to_end_ms`, and satisfy `min_terminal=1`. Actual state stays `canary` because the latency check runs only when observed latency values exist. Expected: a missing latency under a required frozen SLO fails closed or blocks expansion with an explicit unknown result; it cannot be treated as meeting the limit. Strict xfail `test_canary_guard_does_not_pass_without_observed_latency`.

**T21-GUARD-QA-003 / P2 — identical terminal retry fails after auto-stop.** A local terminal with 10 ms against a 1 ms cap is stored and atomically rolls back. Replaying exactly the same `request_id`/arm/payload then raises because the state is `rolled_back` before the existing-event idempotency check. Expected: acknowledge the identical already-recorded terminal without a second event or state change; reject changed payload. Strict xfail `test_retried_identical_terminal_is_idempotent_after_guard_stops`.

The frozen profile digest is only a self-authored simulation marker; no T01 target evidence or measured hardware SLO is bound to it. Actual promotion, online errors, user correction rate and rollback drill remain **NOT RUN / BLOCKED**.
