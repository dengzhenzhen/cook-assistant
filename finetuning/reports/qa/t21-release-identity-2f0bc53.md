# T21 release identity fixed-version QA

Fixed DEV commit `2f0bc532c51fdd57493f7ab2084eaa5ff8db0acf` was integrated into the independent QA worktree as `18351aa`. QA tests were adapted so the successful synthetic shadow/canary producer's release SHA matches the rollout state. A separate mismatch case checks that startup fails before any candidate call and closes the local provider. Both previous service rollback/control invariants remain normal assertions. No actual model or paid API is used.

**Final fixed-version result: 19 passed, 0 xfail, exit 0.** A direct async `lifecycle.lifespan()` check with a mock application database/worker and the real T21 SQLite rollout store passed: a mismatched local release SHA is refused before worker restore, the candidate closes and engine disposes; a matching SHA enters the worker and cleans up on exit. The FastAPI TestClient suite also exercises the aligned synthetic release and mismatched startup rejection. QA-owned Ruff 0.14.5 and `git diff --check` passed.

The first attempt to run the full FastAPI TestClient suite was rejected by automatic approval review due to a usage limit, and a bounded default-sandbox attempt timed out. Approval later became available; the full suite then completed with the result above. Command:

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t21_rollout_qa.py finetuning/tests/qa/test_t21_service_qa.py backend/tests/test_rollout_monitor.py backend/tests/test_rollout_service.py`

Release identity matching here is synthetic format/wiring evidence only; real T20 approved release, live traffic and deployment remain **BLOCKED**.
