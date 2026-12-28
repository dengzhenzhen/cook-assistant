# T16 production wiring: independent initial QA

Fixed business versions: `5398216` (QA integration `688719c`) and import-only `8f52313` (QA integration `a046996`). All inputs below are self-authored format fixtures. No genuine reviewed validation set, Gold, trained adapter, eligible index, model inference, or four-arm quality experiment was run.

## Results

- Targeted T16 producer, consumer, and independent QA: **17 passed, 2 xfailed**. The two strict expected failures below remain open. Existing consumer fixtures were updated to the new execution evidence format while preserving case counts, Gold label/mode/stratum tamper checks, configuration drift, missing-group, and validation/final separation assertions.
- Locked Ruff 0.14.5 on the fixed producer, DEV producer tests, and independent QA tests: **passed**.
- Local self-authored paired wiring exercises base and finetuned variants, direct/layered runners, T12/T14 row writing and `compare()`. It returns `BLOCKED`, with `winner=None`; this is format/control-flow evidence only. The mocked runner is not LoRA evidence.
- Validation producer refuses a simulated review and altered source text; final producer refuses a missing validation freeze; adapter loader fixture checks route, manifest and file SHA before an injected PEFT load.

## Open defects

### T16-WIRING-QA-001 — P1 — frozen configuration is not checked before final Gold access

`run_paired_ablation(stage="final")` checks the validation report and freeze hashes, status and candidate name, then reads Gold. It does not compare `freeze.candidate_binding` with the requested model revision, profile, decoding, index, or adapter configuration before the Gold/index/runner path. `assess_final()` checks configuration only after predictions exist. The strict fixture freezes `base_model_revision=frozen-revision`, requests `changed-revision`, and makes Gold access raise. Actual: Gold is opened; expected: frozen configuration mismatch is rejected before Gold access or model load. See `test_final_rejects_changed_model_revision_before_gold_or_runner`. The same early-gate concern applies to validation case-ID overlap with final Gold; that downstream check also lives in `assess_final()`. No target model was loaded in the reproduction.

### T16-WIRING-QA-002 — P1 — direct/layered validation pairing omits the reviewed output

`validation_pair()` compares request identity, stratum, status/error, and selected metric labels, but omits `final.output` and other final answer content. A self-authored pair with identical request and metric labels but different reviewed `final.output` passes pairing. Expected: two routes must have the same reviewed reference before the paired run. See `test_validation_pair_rejects_same_case_with_different_reviewed_answer`. The fixture isolates this comparison helper; it does not claim real human review.

## T15 adapter contract boundary

The actual T15 `run_pilot()` manifest writes `preflight.model.revision`, `trainer.adapter_model_sha256`, and `trainer.adapter_config_sha256`; T16's verifier reads these same fields and checks adapter bytes before PEFT load. T15 loads from `model_dir`, then `SFTTrainer` saves its PEFT adapter; T16 accepts `adapter_config.base_model_name_or_path` only if it equals the model ID or the current local `model_dir`. A locally encoded training path may therefore be rejected after relocating otherwise identical pinned model bytes. This is a conservative portability limitation, not evidence of a changed adapter or a verified real load. Real adapter reload remains **NOT RUN**.

## Overall

Producer control-flow and synthetic four-arm format checks are partial. T16 production wiring remains **OPEN** on the two P1 defects. Real validation/Gold, source support review, target model evaluation, and quality decision remain **BLOCKED / NOT RUN**.
