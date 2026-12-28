# T18 executor fixed-version independent initial QA

Fixed DEV commit `66422e063f3b503491058ad910f71e176d88f6e3`, integrated in the independent QA worktree as `ded76da`. Basis: `t18-preparation.md` and the original CPU benchmark task/BUDGET. QA used self-authored files, mocked server/process/request hooks and CLI replay; it did not launch a real benchmark or claim target CPU acceptance. MAIN's separate read-only local Q5 engineering receipt at `finetuning/artifacts/t18-cli-66422e0/q5-local-v1` is described below.

## Results

- Targeted command: `PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t18_measure.py finetuning/tests/test_t18_benchmark.py finetuning/tests/test_t18_rag.py finetuning/tests/qa/test_t18_measure_qa.py finetuning/tests/qa/test_t18_executor_qa.py` → **20 passed, 4 strict xfailed**. One xfail is the old low-level T18-QA-004; the other three are new executor defects below.
- Locked Ruff 0.14.5 on changed T18 production files and QA test → **passed**.
- A forced immediate wave deadline marks every started attempt as `timeout` with `whole_wave_deadline_exceeded` and preserves the 10-attempt Toy denominator, including concurrency 1/2/4. The server process kill path and `_stop_server()` terminate→kill→wait/stream-close escalation were exercised with fake processes. This verifies control flow, not live socket cancellation. The module-level read-idle timeout (old QA-004) remains as such; production timed waves have a separate watchdog. Prewarm requests remain uncovered by that watchdog (EXEC-QA-001).
- CLI `replay` accepts an unchanged Toy run, then rejects a changed saved summary even when raw bytes are unchanged. DEV's test separately rejects raw SHA tampering. Engineering scope stays `ENGINEERING_ONLY_NO_TARGET_ACCEPTANCE`; missing frozen target budget is rejected before server startup. Server argv specifies loopback, `-ngl 0` and requested `--parallel`.
- Read-only MAIN local Q5 engineering report: 40 successful measured attempts and 3 warmups; cold request counts at concurrency 1/2/4 are 4/8/16, warm counts 4/4/4. Summary is `INCOMPLETE` because every group is below 30 attempts, and status is engineering-only. Raw rows have client queue delay but no request start/end interval or observed concurrent-in-flight count. This is neither target-host capacity evidence nor a real overlap proof.

## Open executor defects

### T18-EXEC-QA-001 — P1 — warmup requests have no total deadline

`run()` starts a hard watchdog only after the warmup loop. A warmup stream that continuously emits before each httpx idle-read timeout can run past `request_timeout_seconds` indefinitely, delaying all trial waves. The strict fixture observes `_request()` on the warmup path without any active deadline timer. Expected: bound prewarm requests too, while recording failures separately from measured attempts.

### T18-EXEC-QA-002 — P1 — actual output above configured cap is called a bucket match

`_request()` checks actual `output_tokens` only against `minimum_output_tokens`; it does not reject an output count greater than `profile.max_output_tokens`. A self-authored successful response with 33 actual output tokens and a 32-token cap gets `length_bucket_match=True`. The workload schema also has no maximum output-token boundary per named output bucket, so short/long output buckets cannot be independently verified by actual generated length. The strict cap counterexample is in `test_actual_output_over_profile_cap_is_not_a_bucket_match`.

### T18-EXEC-QA-003 — P1 — unreviewed index can be labeled measured RAG overhead

`run_rag()` checks `document_count>0` and catalog hash, but does not require the loaded T13 index to be experiment-eligible and reviewed. With `experiment_eligible=false`/`purpose=unreviewed`, a real-path query hook (no injected `query_fn`) produces a `RAG_OVERHEAD_MEASURED` report. The strict self-authored fixture expects rejection. A later target gate compares index SHA to T17 selection but cannot make this standalone report's approval claim accurate.

## Evidence and coverage limitations

- **Concurrency overlap is not proven by the saved raw schema.** `ThreadPoolExecutor` schedules concurrent futures, yet records only `started_at` wall time, latency and client queue delay. It does not save per-request monotonic start/end or observed maximum in-flight overlap. MAIN's local two-request SSE probe demonstrates overlap for that probe only; the 40-attempt CLI artifact cannot independently prove every concurrency-2/4 bucket reached the requested overlap. This is a T18 acceptance evidence gap, not an inference from the configured `--parallel` flag.
- **Cold requests within one server wave are correlated.** `trials_per_cell=4` produces four cold process launches; at C2/C4 this gives 8/16 request rows, not 8/16 independent cold starts. The deterministic percentile bootstrap resamples individual rows and ignores the shared server/wave, so cold confidence intervals may be overconfident. Report cold process count and use a wave-aware uncertainty method before relying on those intervals for capacity claims.
- Target T01 hardware/performance fields and a selected trained T17 candidate are still absent. The code's target gate checks them, but no real positive target run was possible. Full 30-per-cell workload, actual length bucket distribution, RSS, RAG overhead on an approved index and frozen-budget comparison remain **NOT RUN / BLOCKED**. The CLI's `REVIEW_REQUIRED_TARGET_MEASURED` would still require human review, not release approval.
