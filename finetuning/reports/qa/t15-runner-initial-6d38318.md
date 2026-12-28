# T15 guarded executor: independent first pass

Fixed business commit: DEV `6d38318` (QA checkout `a3268f3`). Scope is offline control-flow and Toy checkpoint verification. No target model or optimizer was started. Synthetic Gold, baseline, 2,000-row pack, and budget files exercise format and gates only; they confer no real training eligibility.

## Findings

| ID | Severity | Reproduction and actual result | Required result |
| --- | --- | --- | --- |
| T15-QA-001 | P1 | `trainer_configuration(..., fp16=True)` produces `SFTConfig.logging_nan_inf_filter=True`. Transformers replaces a nonfinite step loss with a previous average before `Guard.on_log`; the guard cannot reliably stop on the first NaN/Inf. The independent config assertion is strict xfail. | Preserve and reject nonfinite training and validation loss before the trainer filters it. |
| T15-QA-002 | P1 | Make a complete bound Toy checkpoint, then put JSON NaN in `pilot-budget-state.json` for elapsed time and spend. `run_pilot` computes `max(checkpoint_value, NaN)`, silently retains the checkpoint value, and constructs the engine. Strict xfail. | Reject a malformed, nonfinite, negative, or wrong-type accumulated budget state before model/optimizer construction. |
| T15-QA-003 | P2 | Resume a complete bound Toy checkpoint with hot-state peak GPU use 1,000 bytes, then record only 100 bytes in the resumed segment. Final manifest reports 100 bytes. Strict xfail. | Preserve the maximum GPU memory across the entire resumed run. |
| T15-QA-004 | P1 | The complete 2,000-row synthetic fixture has frozen spend/time/memory fields but omits T01 CPU latency and automatic-pass/fallback targets. `preflight` still returns `PRECHECK_ONLY_NO_TRAINING`; strict xfail checks rejection. | Require T01's preregistered hardware/performance/quality ceilings before first real training, as specified by `finetuning/BUDGET.md`, or bind a complete independently frozen T01 record. |

## Confirmed local behavior and limits

- Missing frozen Gold fails before output-directory creation and engine construction.
- Checkpoint verification requires adapter, optimizer, scheduler, trainer, and RNG state files, checks the exact file set and hashes, and binds the preflight digest. The Toy resume fixture exercises these guards.
- Runner reads the chosen route's train and validation splits for training and early stopping. It does not load test or Gold rows into the engine. Native TRL/PEFT call shape was inspected in the fixed source, but no native training or adapter save/reload was run.
- The 2,000-row positive path and missing-target negative path use the pinned local tokenizer and externally mocked authority. Both completed: one positive pass and one strict xfail for missing T01 targets. This confirms that the new pilot gate can return a positive result for fully formed synthetic pack inputs; it does not confer real-data readiness.
- Actual Gold, paired baseline, frozen T01 targets, target GPU training, checkpoint recovery on a real adapter, throughput, and quality remain **NOT RUN / BLOCKED**.

## Validation

`PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_runner.py finetuning/tests/test_pilot_runner.py`: **5 passed, 3 xfailed**. The three strict xfails were separately forced to run and produced the failures above. `ruff 0.14.5` checked the independent QA files after import formatting.

`COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_preflight_2k.py::test_2k_synthetic_wiring_reaches_precheck_only_ready finetuning/tests/qa/test_t15_preflight_2k.py::test_missing_t01_performance_and_quality_targets_cannot_start_pilot`: **1 passed, 1 xfailed** in 284.20 seconds. The xfail represents T15-QA-004; the positive result uses a synthetic complete pack and real pinned tokenizer, with external eligibility mocked.

