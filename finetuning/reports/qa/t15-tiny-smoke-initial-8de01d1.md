# T15 bounded tiny-smoke entry: independent first pass

Fixed business commit `8de01d1`, QA cherry-pick `c5b036b`. This checks CLI/config, TRL configuration, and Toy control flow. It does **not** run an optimizer or authorize any real 2,000-row pack; Gold, true frozen T01 budget, and actual training remain zero.

## Tool behavior confirmed

- `--tiny-smoke-config` accepts the fixed 8 train / 4 validation / 1 optimizer-step preset. Strict bounds reject train >16, validation >8, steps >2 and bool steps. Real FT TRL configuration has `max_steps=1`, eval/save each step, microbatch 1, accumulation 8, and no best-model selection for the smoke.
- A failing full preflight (synthetic Gold/budget rejection) prevents subset selection, engine construction and output directory creation. The smoke runner picks stable sample IDs from the frozen pack only after preflight. Toy execution observes exactly 8 train / 4 validation and writes `pilot-smoke-manifest.json` with `ENGINEERING_SMOKE_NOT_FULL_PILOT`, not the full pilot manifest.
- Checkpoint resume succeeds for the same fixed smoke subset/steps and fails when `max_steps` changes. Ordinary Toy output is marked `real_model_training=False` and cannot authorize the full native pilot. The full pilot without prior smoke fails before tokenizer/model loading. A synthetic structurally valid prior-proof fixture confirms route, preflight data/budget, adapter SHA, curve SHA, and nonempty reload token list are checked; altered route, budget, absent hash, missing curve and empty reload list fail.

**T15-RUNNER-QA-005: CLOSED for bounded entry and format/control-flow scope.** The required actual tiny training smoke, assistant-loss visualization during an optimizer step, adapter save/reload, and full pilot remain **NOT RUN / BLOCKED** until real prerequisites exist.

## New finding

**T15-RUNNER-QA-007 — P1, OPEN: invalid self-reported smoke artifacts can unlock the full native loader.** The unmodified Toy smoke manifest is correctly rejected. However, copy that Toy manifest, set `real_model_training=True`, and supply locally hashed files. Three independent minimal variants then pass `_prior_smoke_sha` and reach `run_pilot`'s tokenizer/model loading boundary:

1. `adapter_model.safetensors` contains arbitrary bytes rather than a valid safetensors adapter, with its matching SHA in the trainer record.
2. `training-curve.json` has the expected format marker but an empty history, with its matching SHA.
3. `reload_generated_tokens` is an arbitrary noninteger string list and the native reload marker is absent.

All three pass because only file existence/hash and nonempty list are checked; the original failure is confirmed by three strict xfails and three forced failures at a sentinel loader. Expected: reject malformed adapter structure, absent train/eval loss observations, and reload evidence not bound to the declared native reload step **before** any real model loader. A separate self-authored fixture with a syntactically valid tiny safetensors file and nonempty train/eval curve verifies the current positive format path; it is explicitly a simulation and never a genuine real-model proof. This QA does not demand cryptographic authentication of an external training process.

## Validation

`COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_smoke.py finetuning/tests/qa/test_t15_runner.py finetuning/tests/test_pilot_runner.py finetuning/tests/test_pilot_training.py` → **35 passed, 3 xfailed**. Forcing the QA-007 cases with `--runxfail` → **3 failed** at the forbidden model loader. Ruff 0.14.5 on the new QA test → passed. The unchanged 2,000-row preflight was not repeated.
