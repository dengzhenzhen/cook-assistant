# T19 offline ledger fixed-version independent initial QA

Fixed DEV commit `e3bfa09abd5eae745578d0f710353c100546a111`, integrated in the independent QA worktree as `7b04776`. Basis: the original T19 task and `t19-preparation.md`. QA used self-authored SQLite, dated rate-card and hot-ledger fixtures; it did not send paid requests, import a real invoice, authenticate a reviewer or run training.

## Result and implemented scope

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_cost_ledger.py finetuning/tests/qa/test_t19_cost_ledger_qa.py` → **5 passed, 2 strict xfailed**. The independent concurrency test sent 10 competing reservations against an exact three-call/Decimal USD/training-seconds cap; exactly three succeeded, a new `PersistentBudget` instance resumed an existing ID without extra charge, and changing that ID's reservation was rejected. DEV fixtures cover separate retry rows, unknown token usage/invoices, dated USD rate card and provider/model mismatch, row snapshot hash changes, exact Decimal cap, and reviewer-declared 10k/20k scenario inputs. Locked Ruff 0.14.5 on T19 module/CLI/tests and independent QA test → **passed**.

This is an **offline ledger and reservation tool**. `reconcile` reads a SQLite snapshot and produces attempt lines, tariff estimates, invoice declarations and unknown flags. `reserve` writes a locked hot ledger but does not dispatch T05/T08 calls or T15 training. There are no production call sites for `PersistentBudget` outside the new CLI. The T03/T05/T08/T15 live workflows are not yet wired to this T19 budget, and actual provider invoice authentication, reviewer minutes, local-teacher energy/rental, GPU pilot and deployment cost are not implemented in this first stage. These are **unimplemented task scope / real-input blockers**, distinct from the two defects below. A self-authored scenario response is labeled `ESTIMATE_FROM_EXTERNAL_REVIEW_DECLARATIONS` with `reviewer_identity_verified=false`; it cannot count as measured yield or a real scale decision.

## Open defects

### T19-QA-001 — P1 — rejected T08 answer hash counted as live candidate

T08 `TeacherClient.request()` stores `answer_sha256` before `_safe_answer`/usage/conversion can reject an answer. A real `thinking_content` response therefore has an answer hash and non-null `error_code`, while no candidate stage is completed. `reconcile()` currently calls every live teacher attempt with an answer hash `success` and increments `live_candidates`. Self-authored one-row SQLite reproduction: `transport_mode=LIVE`, `answer_sha256=hash-of-rejected-answer`, `error_code=thinking_content`, valid token usage. **Expected:** failed attempt, zero candidates, no per-candidate cost denominator. **Actual:** status `success`, one live candidate. This also lets scenario pilot coverage follow a rejected attempt rather than an actual candidate. Strict counterexample: `test_failed_teacher_answer_hash_does_not_create_candidate`.

### T19-QA-002 — P1 — existing-ID resume skips saved aggregate cap check

After validating individual reservation shapes, `PersistentBudget.reserve()` returns an existing matching attempt ID before checking aggregate saved calls/USD/training seconds. Reproduction: plan cap 2 calls, USD 2, 2 seconds; reserve `first` for 1/1/1; add a structurally valid saved `tampered` row for 2/2/2; reserve `first` again. **Expected:** fail closed because saved totals are 3/3/3, above the plan. **Actual:** returns the over-cap state. A caller using the idempotent receipt as dispatch authorization can continue from invalid state. Strict counterexample: `test_existing_reservation_rejects_saved_total_above_hard_cap`.

## Real acceptance boundary

The example rate card is explicitly historical; current prices/currency/terms require external verification before use. T05 `actual_cost_usd` is NULL on current insertion, and an absent invoice remains unknown rather than zero. The real IMPORT snapshot has no paid attempts, so real API cost per candidate, effective-reviewed-sample cost, automatic-success cost and 10k/20k projection are **NOT RUN / BLOCKED**. T01 training spend/runtime remain unfrozen; a passing offline reservation test does not authorize any model/optimizer launch.
