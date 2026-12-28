# T21 controller identity and version fixed-version QA

Fixed DEV commit `dedbbff1d7c4193760c5c85ac662c750b8af6bed`, integrated in QA as `0a751ff`. This report covers the simulation controller only; the later service fixes for SERVICE-QA-001/002 are outside the fixed version.

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t21_rollout_qa.py finetuning/tests/qa/test_t21_service_qa.py backend/tests/test_rollout_monitor.py backend/tests/test_rollout_service.py` → **12 passed, 2 strict xfailed, exit 0**. QA-owned Ruff 0.14.5 → **passed**. The two xfails are the already reported, unfixed service rollback and false-control bugs; neither belongs to this controller commit.

- A non-UUID, non-digest private request string is deterministically hashed before assignment and event persistence; a supplied private event ID is replaced with the normalized request/arm identity. Rollback receipt ID is hashed. The synthetic private string is absent from a SQLite dump. A repeated identity maps to the same assignment.
- Invalid or raw private `job_id`/`source_id`, non-enum mode/source class and a valid but different job UUID are rejected. A valid assigned digest and source digest are accepted. The previous QA-001 privacy assertion stays active.
- An existing `t21-rollout-1` simulation DB fails with an explicit version error when reporting under version 2; no implicit migration or reinterpretation occurs. A non-enum rollback reason is refused without changing shadow state; the enumerated `manual` reason records a rollback.

These tests prove local syntax, normalization and SQLite-state behavior. A digest or UUID may still be produced from private material elsewhere; the actual producer must generate opaque IDs. Live rollout, actual traffic and paid cost are not enabled. SERVICE-QA-001/002 remain **OPEN** in this fixed version; production T21 remains **BLOCKED**.
