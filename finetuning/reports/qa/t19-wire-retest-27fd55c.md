# T19 live reservation repair: independent QA retest

Fixed DEV commit `27fd55c8ab3a20f4f1fa27206521a665399262f6`, integrated in the independent QA worktree as `e77ffea`. The two original strict xfails from `t19-live-wiring-147ef4a-initial.md` were removed; their assertions and the actual offline HTTP responsibility-chain tests remain. No request reached a network socket or provider. `httpx.BaseTransport` responses intentionally exercise the LIVE path using a dummy key; they are self-authored simulation, not billable evidence.

## Result

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_cost_ledger.py finetuning/tests/test_collection.py finetuning/tests/test_teacher.py finetuning/tests/qa/test_t19_cost_ledger_qa.py` → **89 passed, 0 xfail**. Locked Ruff 0.14.5 on changed collection, teacher, cost-ledger modules, DEV and QA tests → **passed**.

- **T19-WIRE-QA-001 closed.** A USD `0.001` frozen minimum with a USD `0.00075` Search provider floor reserves `0.001`; a frozen `0.0005` minimum still reserves the provider floor `0.00075`. Both were checked through the T05 LIVE request method with an in-memory HTTP response, including saved `calls=1` and `kind=search`. A per-process USD `0.00075` cap against the higher frozen price refuses before creating hot state. The original direct-budget counterexample also passes.
- **T19-WIRE-QA-002 closed.** A bound SQLite HTTP attempt paired with a saved `calls=0` row is rejected. The fixed producer records `kind=search`/`fetch` or `initial`/`repair`; reconciliation rejects wrong kind or call count, while the existing-ID resume still rejects an aggregate over-cap state. The original T05 500→200 retry and T08 local teacher 500→200 retry each reserve distinct IDs before transport; a restarted budget refuses new transport after exhaustion. A T08 repair request records `kind=repair`.
- **Historical state protection passed.** A `t19-cost-ledger-1` hot file is refused by the 1.1 LIVE T05 path before the in-memory HTTP transport runs. No automatic migration or reinterpretation of old reservations is claimed. Both LIVE CLIs still require T19 plan/state paths before opening a database.

## Acceptance boundary

These tests verify offline control flow, exact Decimal caps and SQLite/hot-ledger structure. They do not prove provider charging, authenticate invoices or reviewer decisions, run a calibrated LIVE T08 pipeline, or measure local-teacher energy, GPU training or deployment costs. `unknown_actual` remains explicit without invoices; human/effective-sample/all-in denominators and real 10k/20k decisions stay **NOT RUN / BLOCKED**.
