# T18 executor fixed-version independent QA retest

Fixed DEV commit `27d16c5935f3d836c1e99fb7566b4b328f42af9d`, integrated in the independent QA worktree as `910fefe`. This retest uses self-authored workload, fake server processes and local Mock hooks. It does not measure target CPU performance or use a reviewed KB.

## Result

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t18_measure.py finetuning/tests/test_t18_benchmark.py finetuning/tests/test_t18_rag.py finetuning/tests/qa/test_t18_measure_qa.py finetuning/tests/qa/test_t18_executor_qa.py` → **30 passed, 1 strict xfailed**. Locked Ruff 0.14.5 on the changed T18 executor, RAG module and independent QA test → **passed**.

- **T18-EXEC-QA-001 closed for the production executor.** The original independent deadline assertion now observes a timer during warmup. A forced expired warmup kills the owned fake server, aborts before that warm phase's measured wave, leaves no final run manifest, and preserves the prior cold attempt in `raw.partial.jsonl` plus the failed warmup in `warmup.partial.jsonl` (`whole_warmup_deadline_exceeded`, excluded from measured attempts). The separate process-stop test exercises terminate, kill, reap and stream close.
- **T18-EXEC-QA-002 closed.** A successful response with 33 tokens against a 32-token profile cap is outside the bucket. A target workload missing `maximum_output_tokens` is rejected; explicit 1–8 output-token bounds accept 1 and 8 but reject 0 and 9. Engineering-only legacy workload compatibility remains explicit.
- **T18-EXEC-QA-003 closed.** The independent unreviewed-index fixture is rejected before RAG timing. The fixed gate requires T13 `purpose=experiment`, `experiment_eligible=true`, `runtime_only=false`, at least 100 indexed queries and valid source-review/Gold hashes. The producer uses these same manifest fields. The positive producer-style fixture remains `SIMULATED`, not a real reviewed-index measurement.
- **Measured-wave whole deadline remains protected at the production entry.** The immediate watchdog marks all 10 started Toy attempts as `timeout` with `whole_wave_deadline_exceeded`, keeps the attempted denominator and kills each fake server. An unchanged run replays; manifest tampering fails replay. This is control-flow evidence, not a live trickling-SSE or socket cancellation test.

The one strict xfail is the older **T18-QA-004** on the low-level `measure_completion()` helper: its httpx read timeout is idle-only and the helper does not enforce its own absolute deadline. The production executor wraps warmups and measured waves with hard watchdogs, so this helper boundary is not used as target acceptance evidence. Keep the xfail until the helper contract changes or callers are explicitly limited to the production watchdog.

## Remaining acceptance boundary

The target T17 selected candidate, frozen T01 budget and reviewed T13 experiment index are unavailable. Therefore real 30-per-cell CPU measurements, RAG overhead and target performance acceptance remain **NOT RUN / BLOCKED**. The separate evidence gaps from the 66422e0 initial report remain: saved rows do not independently prove C2/C4 request overlap, and cold C2/C4 uncertainty resamples correlated requests rather than server waves. DEV's concurrent changes to those areas were not inspected or tested in this fixed-version retest.
