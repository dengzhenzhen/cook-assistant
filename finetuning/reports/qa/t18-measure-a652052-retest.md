# T18 SSE measurement repair: independent retest

Fixed DEV commit `a652052853bc800f63990c33387b5571a0e7c26e`, integrated in the independent QA worktree as `7b7e85c`. This retest follows `t18-measure-7fff097-initial.md`. Only the first-stage module and self-authored MockTransport streams were exercised; no target CPU run was made.

## Result

- `PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t18_measure.py finetuning/tests/qa/test_t18_measure_qa.py` → **14 passed, 1 strict xfailed**.
- Locked Ruff 0.14.5 on the module and both test files → **passed**.
- T18-QA-001 **closed**: a nonempty final frame can be the first effective content and records the observed 50 ms TTFT. The original assertion is unchanged.
- T18-QA-002 **closed**: a `ReadTimeout` after one content event retains its measured TTFT and timeout status. A 30-attempt synthetic aggregate keeps 27 successes, 2 timeouts and 1 other failure; the timeout with a first token increases known TTFT to 28 while the total attempt count remains 30. Invalid/missing terminal cases also retain already observed TTFT while remaining failed.
- T18-QA-003 **closed**: streamed `青` and `柠` are concatenated in order before SHA256 and byte-count calculation; the empty final stats frame does not replace generated content. The original digest assertion is unchanged.
- T18-QA-004 **open**: `timeout_seconds` remains an httpx read-idle timeout, and a stream with frequent events can exceed it without a whole-request deadline. Its strict xfail remains. The fixed code now describes this policy explicitly, but a later executor still needs a total elapsed ceiling for T18's request budget.

## Scope

The MAIN local two-request Q5 engineering probe recorded at `finetuning/artifacts/t18-7fff097-live/events.json` was read in the first pass; this QA did not rerun its server or rewrite the old receipt. The new code fixes future streamed-output digests, not historical records. CLI, target hardware, frozen T01 budget, 30 real attempts per bucket, actual concurrency/cold-warm scheduling, RSS and raw manifest replay are still outside this module and **NOT RUN / BLOCKED** for target acceptance.
