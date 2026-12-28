# T20 timeout and fallback fixed-version independent retest

Fixed DEV commits `6a9c4eecbd54dafad0fad1c85613c60fc1715e77` and `f46a400029dabbeadcb9aaf22d14d88f27611a85`, integrated in the independent QA worktree as `8dea45d`. The original two strict counterexamples were restored to normal assertions; the T20-QA-001 release-evidence counterexample remains strict xfail. All inputs are self-authored Mock transport and isolated SQLite, with no actual model or cloud request.

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t20_backend_qa.py backend/tests/test_local_provider.py backend/tests/test_continuous_integration.py` → **13 passed, 1 strict xfailed** in the approved test environment. The default sandbox hangs on FastAPI TestClient AnyIO teardown even after the cases finish; the approved environment exits 0. QA-owned Ruff → **passed**. The existing T20 backend lint findings from the initial report remain unaddressed in these two focused fixes.

- **T20-QA-002 closed for queue plus HTTP.** The original 0.6-second wait plus 0.6-second in-memory response under a one-second cap now times out, and the semaphore is released. The fixed code computes one remaining HTTP allowance after queue admission. Routing and chat-template work still occur before that clock starts, so this result covers the queue/inference window, not an independently preemptive whole import-job deadline.
- **T20-QA-003 closed.** An explicitly enabled local-timeout→cloud-failure path returns `error_code=cloud_fallback_failed` and `fallback_reason=timeout` while keeping the job failed and recipe absent. Default-disabled fallback still makes zero cloud calls, even with a dummy key.
- **T20-QA-001 remains OPEN** at this fixed version: the release loader still accepts status-only T16/T18 declarations with inconsistent validation hashes and an incomplete zero-attempt CPU summary. A separate submitted DEV fix is outside this report's fixed version.

Real T16/T18 release evidence, reviewed runtime KB, target model and paid fallback remain **NOT RUN / BLOCKED**.
