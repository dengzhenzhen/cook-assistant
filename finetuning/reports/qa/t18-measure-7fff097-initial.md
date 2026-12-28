# T18 measurement module: independent first-stage QA

Fixed DEV commit `7fff0977e1f7ebf8b37094d4f5a166b122439eb5`, integrated in the independent QA worktree as `87ffbf3`. Scope is the SSE measurement/aggregation module only. T18 CLI, frozen target CPU budget and genuine capacity run are separate later work. All automated inputs below are self-authored MockTransport streams and fake clocks; no model/server was launched by QA.

## Results

- `PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t18_measure.py finetuning/tests/qa/test_t18_measure_qa.py` → **9 passed, 4 strict xfailed**.
- Locked Ruff 0.14.5 on `t18_measure.py` and both test files → **passed**.
- Complete stream: first nonempty content, final token/timing data, prompt echo, unknown queue time and event hashes are captured. Missing final, `truncated=true`, contradictory final token count and changed prompt yield failed attempts. A 30-attempt synthetic cell keeps 27 successes, 2 timeouts and 1 other failure in its denominator; TTFT has 27 observed/3 missing and nearest-rank p50/p95 33/45 ms. This is arithmetic, not an actual capacity measurement.
- Read-only MAIN local probe `finetuning/artifacts/t18-7fff097-live/events.json` SHA256 `b421edfe395e59ddc67c9e73c15e194df93821715150b16987ba053992ac6a91`: 2 successful concurrent engineering requests, each 10 predicted tokens and 9 nonempty content events. Both have unknown server queue time; this does not satisfy a 30-attempt bucket or target-host acceptance.

## Open measurement bugs

### T18-QA-001 — P2 — nonempty terminal frame loses observed TTFT

`SSEMeasurement._flush()` records first content only when `stop` is false. A valid terminal frame containing the only nonempty content and one output token yields `ttft_observed=false` and `ttft_ms=null`. The strict fixture expects the observed 50 ms. The current MAIN probe has empty terminal content, so this is a bounded protocol edge rather than an observed production failure.

### T18-QA-002 — P1 — partial timeout discards observed TTFT

After a content event has arrived, an `httpx.ReadTimeout` produces a timeout row with `ttft_ms=null` even though the collector measured a first-content timestamp. The strict partial-stream fixture preserves one event and expects that observed TTFT. Timeout must still count as an unsuccessful attempt; its already observed first-token timing should remain available with a clear timeout status.

### T18-QA-003 — P1 — response digest hashes only final stats frame

`response_content_sha256` is computed from `final["content"]`, not the concatenated generated content events. The independent two-chunk fixture expects SHA256 of `青柠` but receives SHA256 of empty string. The read-only local probe confirms this on both real engineering requests: each has 9 nonempty chunks/10 predicted tokens yet both store the empty-string digest `e3b0c442...b855`. This breaks replayable output identity; per-chunk hashes alone do not identify the complete ordered output in one field.

### T18-QA-004 — P1 — timeout is a read-idle value, not an overall deadline

`measure_completion()` passes `timeout_seconds` to httpx but does not compare the monotonic elapsed time against a total deadline while consuming SSE. A stream with frequent chunks can exceed that duration and still return `success`; a fake monotonic-clock fixture demonstrates the missing check. The timeout is therefore a per-read idle guard, not the total-request ceiling in the measurement contract.

## Unimplemented, not counted as bugs in this stage

This fixed commit has no T18 CLI/run orchestration, target-host identity and frozen T01 budget binding, actual cold/warm or concurrency 1/2/4 scheduling/overlap proof, measured length-bucket assignment, RSS sampler, ≥30 real attempts per cell, persisted raw-file manifest/SHA replay, confidence intervals, RAG-overhead split or release recommendation. `summarize_records()` groups caller-supplied fields and marks attempt coverage; `MEASURED` is not a budget PASS. These are next-stage acceptance checks, not results to infer from the two local probe requests. T18 target release acceptance remains **BLOCKED / NOT RUN**.
