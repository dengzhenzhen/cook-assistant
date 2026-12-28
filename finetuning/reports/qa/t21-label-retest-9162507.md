# T21-QA-001 fixed-version independent retest

Fixed DEV commit `9162507f135b2002e19a0602b1fcd601f4a4a0b9`, integrated into the QA worktree as `ab26ba4`. The original private-`job_id` counterexample is a normal assertion again. Added checks reject raw Chinese recipe text in `source_id`, non-enum `mode` and `source_class`, and a job ID different from the assigned request ID; a valid opaque job/source label succeeds and is counted once.

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t21_rollout_qa.py backend/tests/test_rollout_monitor.py` → **7 passed, 0 xfail, exit 0**. QA-owned Ruff 0.14.5 → **passed**. The DEV monitor/CLI source passes Ruff, while `backend/tests/test_rollout_monitor.py` still has one import-order I001.

**T21-QA-001 closed for the tested telemetry label bypass.** The controller now requires opaque syntax for `job_id` and `source_id`, an enumerated mode/source class, and an event job ID matching its assigned request ID. This checks form and assignment consistency. An ASCII string can still contain private meaning while satisfying the opaque regex, so the eventual production producer must generate IDs rather than pass raw user content. No production producer has been fixed or tested here.

All T21 events remain self-authored `SIMULATED` inputs. Actual shadow/canary assignment, billable cost, target SLO, user correction and real rollback are **NOT RUN / BLOCKED** pending production wiring and release evidence.
