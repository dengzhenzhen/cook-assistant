# T18 low-level deadline independent QA retest

Fixed DEV commit `88bede8d11e56a1021496102b0557161e46521ff`, integrated in the independent QA worktree as `9505124`. This retest used in-memory HTTP streams and the existing Toy executor hooks. It did not run a real model, target CPU benchmark or approved RAG retrieval.

## Result

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t18_measure.py finetuning/tests/test_t18_benchmark.py finetuning/tests/test_t18_rag.py finetuning/tests/qa/test_t18_measure_qa.py finetuning/tests/qa/test_t18_executor_qa.py` → **38 passed**. Locked Ruff 0.14.5 on changed T18 modules, CLI and these tests → **passed**.

- **T18-QA-004 original line-delimited trickle counterexample now passes without xfail.** Once a complete SSE line crosses the configured elapsed deadline, the helper records `whole_request_deadline_exceeded` rather than success. A deadline before first content keeps TTFT unknown; one after observed content preserves its 10 ms TTFT and partial event evidence. A broken stream after content remains a failed attempt with observed TTFT and monotonic start/end timestamps.
- **Versioned replay boundary passed.** The fixed producer stamps raw/summary protocol `t18-measure-1.1` and CPU/RAG manifest versions 1.1 with code SHA bindings. CLI replay rejects the earlier read-only local Q5 engineering receipt `q5-local-f520a50` with exit 2 and `historical receipts need their original rules`. Current-version Toy run/replay and tamper regressions pass in the targeted suite. Historical 1.0 statistics require the original code to replay and cannot be silently compared as 1.1 wave-cluster results.
- **Hard-stop scope is explicit.** The helper checks the elapsed clock when `iter_lines()` emits a line and after stream exit. An in-memory response that yields 20 byte fragments without a complete line consumes all 20 before the helper decides `timeout`; its recorded elapsed time exceeds the budget. This is a cooperative line-boundary check, not an independent preemptive deadline. Production `run()` separately kills its owned server at the absolute warmup/wave deadline; prior independent tests verify the kill and failed-attempt/partial-raw paths with fake processes. This distinction should remain in user-facing claims.

The real target candidate, frozen T01 budget, approved T13 experiment index and 30-attempt-per-cell target measurement remain **NOT RUN / BLOCKED**. These Mock results verify local timing and report behavior only.
