# T15 failed-run budget persistence: fixed-version QA

Fixed DEV commit `02781a4`, QA cherry-pick `1e2beb0`. **T15-RUNNER-QA-006 CLOSED for Toy control-flow scope.** No real optimizer, target model, or Gold data was used.

The former strict xfail is now an ordinary assertion. Starting from a bound checkpoint and hot budget of 150 seconds / USD 0.2, an injected Toy `engine.train` consumes 30 seconds then raises before the first step callback. The original `RuntimeError` propagates, while the hot ledger records at least 180 seconds and the corresponding incremental spend. A constructor that consumes 25 seconds before raising behaves likewise. If the Toy clock becomes NaN during a failing train call, the original error still propagates and the preexisting finite 150-second/USD 0.2 ledger remains valid; no NaN state is persisted.

`PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_runner.py finetuning/tests/test_pilot_runner.py` → **22 passed**. Ruff 0.14.5 on the touched QA test → passed. The long 2,000-row preflight was deliberately not rerun because this commit changes only the runner's error path; its prior fixed-version receipt remains in `t15-runner-fixed-2649544.md`.

Real interrupted CUDA training, optimizer state recovery, wall-clock accounting under an OS kill, adapter reload, and quality remain **NOT RUN / BLOCKED**. RUNNER-QA-005's bounded tiny-training-smoke entry is separately OPEN pending a fixed implementation.
