# T21 first fixed-version independent QA

Fixed DEV commit `18d1bafc8a94778d29b1576e833449240dbd8171`, integrated into the isolated QA checkout as `77482d7`. Scope is the **offline SQLite simulation/controller and CLI only**. No backend import worker, real local model, cloud provider, actual shadow traffic, real canary or production rollback is connected in this version. All test events and costs are self-authored.

## Result

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t21_rollout_qa.py backend/tests/test_rollout_monitor.py` → **6 passed, 1 strict xfailed, exit 0**. QA-owned Ruff 0.14.5 → **passed**. The fixed DEV monitor and CLI source pass Ruff; `backend/tests/test_rollout_monitor.py` has one I001 import-order finding. This style finding does not change the behavioral result.

- **State and real-traffic guard passed locally.** `LIVE` and any other non-`SIMULATED` scope are rejected at initialization; shadow starts at 0% local visibility; assignment identity survives SQLite reopen, while a conflicting request ID or duplicate initialization is refused. The report says `SIMULATED_NOT_RELEASE_ACCEPTANCE`.
- **Pairing, denominators and costs passed locally.** Missing visible and shadow terminal events remain explicit. A 3-assignment fixture with one success, one timeout and one missing visible event reports automatic pass `1/3`, not `1/2`, and blocks promotion while shadow pairs are incomplete. Cash and local estimates remain separated by visible/shadow arm; unknown cash and missing timing values carry explicit counts/N. These are input declarations, not invoices or measured CPU cost.
- **Rollback and replay passed locally.** One rollback receipt is idempotent, rejects changed reason, cancels a pending visible request, refuses later assignments and returns `manual` when no previous release was named. CLI `verify` matches the untampered report and fails after an event payload is changed in SQLite. This proves comparison with current local state, not authenticated external traffic or a production route switch.

## Open defect

**T21-QA-001 / P1 — ordinary telemetry accepts private text in an allowed label.** Assign a synthetic request; call `record()` with an otherwise valid control success event and `job_id="我家私房菜：鸡蛋2个，手机号13800000000"`. Expected: reject the non-opaque job label before writing telemetry. Actual: `record()` accepts it and stores the event payload in `rollout_events.payload_json`; the independent test remains strict xfail. The code only limits `job_id` and `source_id` to 100 characters and does not enforce opaque identifiers for those labels. This contradicts the T20/T21 default-log requirement to omit raw private recipe/contact content. Reproduction: `finetuning/tests/qa/test_t21_rollout_qa.py::test_event_labels_reject_private_recipe_text` on the fixed commit. No production request was sent.

## Unimplemented / not yet accepted

The CLI's `promote()` checks pair completeness and critical-error flags but has no frozen T01 SLO, quality threshold, T19 cost cap, approved T20 release or live assignment source. Because scope remains simulation-only, these are **not** counted as a live-gate regression in this first-stage report; they remain required before any real promotion. The current `rollback()` changes only its SQLite state and does not switch `COOK_AI_PROVIDER`, drain a real worker, or preserve existing Recipe rows under a production transition. Real shadow comparison, controlled traffic, user correction rate, billable cost and actual rollout/rollback drills remain **NOT RUN / BLOCKED**.
