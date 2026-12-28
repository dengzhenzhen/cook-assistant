# T15 tiny training smoke entry: fixed-version QA

Business version inspected: DEV `6d38318` plus the later T23-only commits `6b19433` and `b198b68`. This is a read-only interface and task-contract check. No model, optimizer, or training data was loaded.

**T15-RUNNER-QA-005 — P1, OPEN.** T15's original implementation sequence explicitly requires an extremely small training smoke to inspect assistant-only loss and EOS before the full 2,000-sample pilot. The current executor has no reproducible bounded training-smoke mode:

- `PilotConfig` fixes `epochs` to 1–3 and exposes no `max_steps` or sample bound. `trainer_configuration` passes the full epoch count to TRL and no `max_steps`.
- `run_pilot` reads and masks every row of the selected route's train and validation files, then passes both complete lists to the engine. Its preflight requires at least 2,000 effective train records; this is appropriate for the full pilot and should remain intact.
- `run_pilot.py --help` offers pack, route, version and resume arguments, with no smoke flag or separate output/manifest marker. `prepare_pilot.py` checks data without optimizing; `smoke_model.py` is a T02 model/PEFT compatibility smoke, not a bounded T15 assistant-loss training step.
- A short runtime ceiling can stop an arbitrary full run but cannot guarantee one fixed tiny batch/step, record the intended sample subset, or distinguish the resulting artifact from a full pilot.

Expected tool coverage: after the same real-data and budget authorization guards, a separately versioned training-smoke run should pin the tiny subset/step count, preserve the assistant/EOS mask evidence, enforce budget and checkpoint integrity, and label the result as engineering smoke rather than a full pilot. The 2,000-record full-pilot gate must not be weakened to make a tiny fixture trainable. The missing real Gold/pack/budget currently blocks execution but does not remove this required code path.

Evidence: `docs/recipe-distillation/tasks/lora-pilot.md` implementation step 1; `PilotConfig`, `trainer_configuration`, `run_pilot`, and `run_pilot.py --help` on the fixed version. This check did not re-run the long 2,000-row synthetic preflight and did not start target training. Actual smoke, adapter, and full pilot remain **NOT RUN / BLOCKED**.
