# T20 backend local-provider fixed-version independent initial QA

Fixed DEV commit `a0a0d07d344605e1804de52fb5399b3fd4f68271`, integrated into the independent QA worktree as `637256d`. Basis: original T20 task and `t20-preparation.md`. All HTTP, provider, release and SQLite inputs were self-authored Mock fixtures. No approved model, Gold corpus, real local service or cloud request was used.

## Result and verified scope

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t20_backend_qa.py backend/tests/test_local_provider.py backend/tests/test_continuous_integration.py` → **10 passed, 3 strict xfailed**. The backend TestClient suite hung during AnyIO teardown in the default sandbox after executing the cases; the same local-only suite exited 0 in the approved unsandboxed test environment. QA-owned test Ruff → **passed**. Ruff 0.14.5 on fixed T20 backend files/tests is **not clean**: three direct issues in new `local_provider.py`/`test_local_provider.py` (two import-order, one unused import), alongside preexisting compact-style errors in changed service modules. This lint gate was not treated as passed.

- A self-authored local draft remains `confirmed=false`; after user confirmation, the existing Recipe save path retains `estimated_fields`, and `/plans/from-recipes` receives its ordered continuous group. Repeating the same input/release reuses the job; changing release SHA creates a new job. The import-job API exposes `used_sources` for the local result.
- With fallback disabled, a local timeout leaves a failed job with `error_code=timeout`, and an instrumented cloud function is never called even when a dummy key exists. Existing DEV tests cover loopback-only URL rejection, nonthinking prompt, T01 non-success output and prompt-echo validation.
- Producer-shape inspection: T18 `preflight()` does place `scope` and `model_sha256` at the report top level, and T16 `assess_final()` emits `candidate`. The defects below concern missing *relationship and report verification*, not those field paths.

## Open defects

### T20-QA-001 — P1 — runtime release gate accepts status-only upstream reports

`load_release()` hashes each declared file, but for T16 only reads `status`, empty `blockers` and matching `candidate`; for T18 it reads only target status/scope/model SHA. It does not verify T16 freeze hash or its validation-report binding, four-arm final assessment, or T18 measurement version/raw/summary/target-cell evidence. A self-authored release with valid dated declaration and file hashes, but T16 assessment/freeze **different** `validation_report_sha256` values and a T18 `summary=INCOMPLETE`, zero attempts and no raw files, is accepted by `load_release()`. Expected: reject before treating these as qualifying release evidence. This does not claim to authenticate the declared reviewer; the counterexample is about producer-format and cross-file checks. `build_local_provider()` later validates index/tokenizer files and may still reject this synthetic fixture; it cannot repair the T16/T18 release-evidence gap once a genuine runtime index exists. Strict case: `test_release_rejects_minimal_status_only_upstream_files`.

### T20-QA-002 — P1 — queue wait and HTTP each receive the full local timeout

`LocalRecipeProvider.complete()` waits up to `timeout_seconds` for its semaphore, then separately waits another full `timeout_seconds` for HTTP. With a one-second config, a self-authored 0.6-second queue wait plus 0.6-second response succeeds after about 1.2 seconds. Expected: one total request deadline including queue and inference. The route/template phase is currently outside both waits. Strict case: `test_local_total_deadline_includes_queue_wait_and_http`.

### T20-QA-003 — P1 — failed cloud fallback drops failure provenance

An opted-in local timeout sets `metadata['fallback_reason']`, then a simulated cloud `AIError` fails. The generic exception handler overwrites `job.payload` with `{}`, so polling returns `error_code=null` and no fallback route/reason. Expected: a stable failure code and recorded fallback cause/provider without raw private content. Strict case: `test_cloud_fallback_failure_keeps_failure_code_and_route`. Fallback is disabled by default and the independent negative case confirms no accidental cloud call.

## Acceptance boundary

Real T16 selected winner and approval, T17 model artifact, T18 target CPU report, T19 cost decision and reviewed runtime KB are absent. Therefore local runtime enablement, actual model quality, cache behavior across real model/prompt/index versions and paid fallback are **NOT RUN / BLOCKED**. The successful Mock save/schedule test demonstrates wiring only. Saved Recipe currently keeps `source_type`/`estimated_fields`, while detailed `used_sources` lives on the import job; end-to-end user correction and provenance retention should be checked again when the release gate is repaired.
