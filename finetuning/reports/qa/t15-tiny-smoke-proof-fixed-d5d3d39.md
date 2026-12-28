# T15 smoke-proof structure: independent fixed-version QA

Fixed DEV commit `d5d3d39`, QA cherry-pick `54a44b7`; exact QA snapshot `f2a8d59`. **T15-RUNNER-QA-007 CLOSED for local proof-structure and binding checks.** This cannot certify that any external optimizer ran. Real Gold, actual tiny training, adapter recovery, and full pilot remain **NOT RUN / BLOCKED**.

The three formerly strict xfail cases passed as ordinary assertions. They require a Toy smoke manifest relabeled as real to fail before the native loader when its adapter is arbitrary non-safetensors bytes, its curve has no train/eval observations, or its reload token list is unbound strings without the native marker. A self-authored structurally valid safetensors file containing LoRA A/B tensors, matching adapter config, nonempty step-1 train/eval curve, and typed reload binding passed the positive format path. This positive fixture is synthetic and does not assert that a model was optimized or reloaded.

Adjacent tamper cases reject adapter rank mismatch, missing validation loss, changed prompt-token digest, and wrong validation sample ID. Missing hashes/files, route change, preflight budget change, changed smoke steps on resume, and unmodified Toy output retain their prior rejection checks. Full preflight still precedes subset selection and engine construction.

Producer/consumer source-path check: `run_pilot` derives the first selected validation prefix digest before the engine and includes it in the preflight/checkpoint binding. `NativePilotEngine` writes `t15-training-curve-1` from Trainer history, calls PEFT `save_pretrained(..., safe_serialization=True)` for adapter model/config files, reloads that adapter over the pinned base, and returns hashes plus model revision, tokenizer digest, prompt digest, validation sample ID and generated token IDs. `_prior_smoke_sha` consumes those same fields, parses safetensors and LoRA config, checks finite train and eval loss within the step bound, and matches reload bindings before a full pilot proceeds. Actual CUDA execution of the producer remains untested.

## Validation

The independent QA used `git archive f2a8d59` at `/tmp/recipe-distillation-qa-t15-f2a8d59`, the restored locked Python 3.10 FT environment at `/root/cook-assistant/finetuning/.venv`, and the pinned local Qwen3-0.6B tokenizer directory. Command:

```sh
COOK_DISTILL_TOKENIZER_DIR=/root/cook-assistant/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_smoke.py finetuning/tests/qa/test_t15_runner.py finetuning/tests/test_pilot_runner.py
```

Result: **36 passed**, exit code **0**, 7.83 seconds; two nonfatal NVML initialization warnings. The exact output and exit receipt are `/tmp/t15-f2a8d59-qa-retest.log` and `/tmp/t15-f2a8d59-qa-retest-exit.txt`. Ruff **0.14.5** on the independent T15 smoke QA test passed. No long 2,000-row preflight or target model optimizer was run.
