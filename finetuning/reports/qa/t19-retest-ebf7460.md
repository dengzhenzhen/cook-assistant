# T19 fixed candidate/budget repair independent QA

Fixed DEV commit `ebf7460be082cd1773bb7b5417e7872c220adefa`, integrated into the independent QA worktree as `7f7464f`. The initial e3bfa09 counterexamples are in `t19-initial-e3bfa09.md`; both strict xfails were removed without dropping their behavior assertions. All inputs below are self-authored and offline.

## Result

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_cost_ledger.py finetuning/tests/qa/test_t19_cost_ledger_qa.py` → **12 passed, 0 xfail**. Locked Ruff 0.14.5 on the T19 module, CLI, DEV tests and independent QA tests → **passed**.

- **T19-QA-001 closed in the offline tool.** The original T08-style `thinking_content` row retains an answer hash but is reported as failed, with zero live candidates and no candidate-cost denominator. A positive self-authored T03 `labeled` stage plus T08 accepted answer binds attempt ID, source ID/version, raw/clean hashes, model, answer content/hash and parsed output; it counts exactly one candidate. Changing the clean hash or parsed output removes the candidate count. DEV's test also covers a rejected answer after a valid stage fixture.
- **T19-QA-002 closed.** An existing attempt ID no longer bypasses the aggregate saved-call/USD/training-seconds check. The original 3/3/3 saved totals under 2/2/2 caps raise before returning an idempotent receipt. The unchanged concurrent case still permits exactly three of ten competing reservations at the Decimal cap; a clean resume of an existing reservation remains idempotent, and altered reservation details fail.
- Adjacent fixed-version DEV tests cover SQLite/rate/invoice replay drift, source raw-hash mismatch, reviewer-declared scenario sensitivity, and T15 final/hot-ledger resource estimate separated from an optional invoice declaration. This verifies format and arithmetic only; a structurally valid external manifest or reviewer string is not authentication of training or human review.

## Remaining T19 boundary

The T19 reservation tool still has no production dispatch integration with T05/T08/T15. Real paid attempts, provider invoices, human review minutes, local teacher throughput/energy, actual GPU training and target deployment costs are absent. Current prices and data/model terms require external verification. Unit costs and 10k/20k real expansion conclusions remain **NOT RUN / BLOCKED**. The example rate card and all QA fixtures are estimates or simulation, not a cash receipt or candidate-quality measurement.
