# T15 guarded executor fixed-version QA

Fixed DEV commits: `c3fef94` (batch configuration) and `2649544` (loss, resume, T01 targets), cherry-picked as QA `f382387` and `cae552d`. All external Gold, budget approver, and 2,000-row pack facts in the positive fixture remain self-authored simulations. No target model, optimizer, adapter, or real training was run.

## Regressions

| ID | Status | Independent check |
| --- | --- | --- |
| T15-RUNNER-QA-001 | CLOSED, tool scope | Real FT TRL configuration now sets `logging_nan_inf_filter=False` and `logging_steps=1`, exposing each nonfinite step loss to the guard; microbatch train/eval 1 and gradient accumulation 8 are explicit. This verifies configuration, not an actual CUDA optimizer step. |
| T15-RUNNER-QA-002 | CLOSED, tool scope | Toy checkpoint with persisted NaN elapsed/spend is rejected before constructing the Toy engine. Inf, negative, and bool hot-budget values also fail before engine construction. Checkpoint file set/hash and accumulated budget binding still hold. |
| T15-RUNNER-QA-003 | CLOSED, tool scope | Toy resume with hot-state peak GPU 1,000 bytes and new segment peak 100 bytes retains at least 1,000 in the final manifest. |
| T15-RUNNER-QA-004 | CLOSED, tool scope | Complete self-authored 2,000-row pack plus all frozen T01 hardware, latency, quality, and spend fields reaches `PRECHECK_ONLY_NO_TRAINING`; removing CPU p95 and minimum auto-pass fails. Target validator also rejects bool core count, NaN latency, available RAM above physical, zero auto-pass, and p50 above p95. The positive fixture never counts as real authorization. |
| T15-RUNNER-QA-005 | OPEN | Separately reported bounded tiny-training-smoke entry is absent in this fixed version. |
| T15-RUNNER-QA-006 | OPEN, P1 | Toy resume starts at 150 seconds / USD 0.2; `engine.train` advances a controlled clock by 30 seconds, then throws before its first callback. `run_pilot` propagates the error but hot budget state remains at 150 seconds, so another resume can omit the failed segment. A strict xfail confirms the missing persistence, and forced execution fails at `150 < 180`. The runner needs error-path time/spend accounting without weakening the failure. |

## Evidence and limits

The fast regression suite `PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_runner.py finetuning/tests/test_pilot_runner.py` finished **18 passed, 1 xfailed**; targeted QA-006 forced with `--runxfail` confirms the expected failure. The pinned-tokenizer 2,000-row positive, missing-target negative, and five target-type/consistency cases ran as one batch: **7 passed in 358.50 seconds**, exit code **0** independently preserved in `/tmp/t15-qa-2649544-exit.txt` with log `/tmp/t15-qa-2649544-pytest.log`. Command:

```sh
COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_preflight_2k.py::test_2k_synthetic_wiring_reaches_precheck_only_ready finetuning/tests/qa/test_t15_preflight_2k.py::test_missing_t01_performance_and_quality_targets_cannot_start_pilot finetuning/tests/qa/test_t15_preflight_2k.py::test_t01_targets_reject_invalid_types_nonfinite_and_inconsistent_limits
```

Ruff 0.14.5 checks touched QA tests.

Native CUDA step loss, actual budget stop during optimizer execution, adapter save/reload, checkpoint resume on real weights, throughput, quality, and all actual external prerequisites remain **NOT RUN / BLOCKED**. The Toy engine and simulated frozen fields cannot authorize training.
