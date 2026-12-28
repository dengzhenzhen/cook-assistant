# T19 live-call reservation wiring: independent initial QA

Fixed DEV head `147ef4ad92ac374ca3f9a1048b986f8ea9ecdbbc` (three commits after `ebf7460`), integrated into the independent QA worktree as `a6063fa`. QA used only self-authored files and in-memory `httpx.BaseTransport` implementations. These transports deliberately exercise the LIVE code path without any socket or real key; `TEST_ONLY_NO_LIVE_KEY` is a dummy string. No paid API, human approval, local model or optimizer was run.

## Result and verified wiring

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_cost_ledger.py finetuning/tests/test_collection.py finetuning/tests/test_teacher.py finetuning/tests/qa/test_t19_cost_ledger_qa.py` → **80 passed, 2 strict xfailed**. Locked Ruff 0.14.5 on the changed T19/T05/T08 modules, CLIs and QA test → **passed**.

- T05 LIVE Search received a simulated HTTP 500 then 200. It wrote two distinct reservation IDs before the two transport attempts; CollectionLedger stored both IDs in SQLite. T19 reconciliation matched both IDs to the hot ledger, counted two reserved calls and one still-unknown actual billable charge. A new process budget using the same state refused another request before the in-memory transport was invoked. The 500 retry remains in the attempt denominator.
- T08 LIVE local-teacher `TeacherClient.request()` received simulated HTTP 500 then 200. Both attempts got distinct prior hot-ledger reservations, including the failed one. After constructing a new budget from that state, the next request was refused before transport. This tests the request method and resource reservation, **not** a LIVE `TeacherPipeline`: real T06 human calibration is absent and was not forged.
- Both LIVE CLI commands reject omitted `--t19-plan`/`--t19-state` with exit 2 before opening a SQLite database. Existing simulated/import workflows remain covered by the adjacent T05/T08 tests. Historical unbound rows and crash-orphan reservations are exposed in the reconciliation report rather than silently counted as verified cash; absent provider invoice remains unknown. The local-teacher and human cost categories remain unknown even when HTTP latency exists.

## Open defects

### T19-WIRE-QA-001 — P1 — higher frozen per-call floor prevents T05 dispatch

The T19 plan's `price_usd` is a minimum per-call reservation. With a conservative plan price of USD `0.001` and matching USD/call caps, T05's LIVE `CallBudget` still defaults to USD `0.00075` and passes that amount to `PersistentBudget.reserve()`. The latter correctly rejects the understated reservation, but the T05 CLI has no path to reserve the higher declared amount; the attempted batch fails before any HTTP call. **Expected:** reserve at least the frozen price while preserving the T05 USD `0.00075` floor. **Actual:** `ValueError: reservation cannot understate call price or be empty`. Strict counterexample `test_live_t05_uses_higher_frozen_reservation_price`. The same configuration mismatch should be checked on T08 if its frozen price exceeds `worst_case_call_cost()`.

### T19-WIRE-QA-002 — P1 — SQLite attempt matches a zero-call hot reservation

`reconcile(..., budget_state=...)` verifies an HTTP attempt's reservation ID exists and is unique, then sums saved calls. It does not require that the linked reservation represent **one** API attempt. Self-authored reproduction: reserve one Search call, record its ID in `collection_attempts`, then change that saved row's `calls` from 1 to 0 while leaving its USD amount valid. **Expected:** reject the inconsistent SQLite/hot-ledger binding. **Actual:** report accepts `matched_attempts=1` with `reserved_calls=0`, understating call usage. Strict counterexample `test_reconciliation_rejects_zero_call_reservation_bound_to_http_attempt`.

## Remaining acceptance boundary

The hot state conservatively charges a crash after reservation, but a simulated LIVE transport cannot prove real provider billing or recovery of an in-flight external call. T05/T08 paid traffic, current price-card verification, provider invoices, human-reviewed yield, local teacher energy/rental, T15 real training and target deployment remain **NOT RUN / BLOCKED**. The T19 tool does not authenticate external invoices/reviewer identities; the scenario is still a declared sensitivity estimate, not a real 10k/20k scale decision.
