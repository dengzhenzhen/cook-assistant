# T17 guarded export: independent first-pass QA

Fixed DEV commit `03ee682d3a7bcc12372b400a578c88a8ccb2afb8`, integrated in the independent QA worktree as `082a9e6`. The original task and `t17-preparation.md` were used as the acceptance basis. Self-authored files and Toy commands test control flow only. No real T15 adapter, T16 frozen selection, human-reviewed Gold, merge, GGUF generation, or target CPU quality run was performed.

## Executed checks

- `PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t17_export.py finetuning/tests/test_t17_regression.py finetuning/tests/qa/test_t17_export_evidence.py`: **7 passed, 3 xfailed**. The three strict expected failures below are open.
- Locked Ruff 0.14.5 passed on both new source modules, CLI, DEV tests and independent QA test.
- CLI `preflight` with the committed placeholder example exits 2 on a missing local model input in this QA checkout. This confirms failure behavior only; it does not establish eligibility.
- The preflight code checks pinned base file hashes, T15 adapter file hashes/format and curve/reload metadata, Gold/selection declarations, llama.cpp revision and license file before the actual merge loader. `merge` creates a versioned directory and records hashes; F16 and Q8/Q5/Q4 transitions are ordered, use offline subprocess settings and clean temporary outputs on command failure. The scripted checks use Toy outputs, so CPU-load and model quality gates remain untested.

## Open defects

### T17-QA-001 — P1 — incomplete T16 matrix can pass export preflight

The production `preflight()` accepts a self-authored final matrix containing only the `finetuned` arm, a self-authored `HUMAN_DECISION_REQUIRED` assessment, and a same-hash selection. It does not recompute `ablation.compare()`/`assess_final()` from the four recorded arm snapshots or require the matrix's four arms and paired Gold evidence. The independent regression `test_export_preflight_rejects_one_arm_unrecomputed_t16_matrix` expects rejection; actual result is `PREFLIGHT_ONLY_NO_EXPORT`. The fixture explicitly mocks external review/Gold and is not a real candidate. The concrete failure is that forged or incomplete local reports can clear this software gate.

### T17-QA-002 — P1 — stage approval is not bound to a comparison snapshot

`_approval()` accepts a stage report with `case_count=300`, two route keys and `source_audits.{stage}.complete=true`, even when `stage_manifests` and actual stage row snapshots are absent. An approval can hash this synthetic report and unlock the next command. The strict regression `test_stage_approval_rejects_report_without_stage_manifests` isolates the bypass. Expected: stage approval must bind a report that `compare_stages()` can reproduce from hashed stage manifests and Gold rows before F16 conversion or quantization. External reviewer identity authenticity remains outside this programmatic check.

### T17-QA-003 — P1 — F16 conversion does not recheck approved merged weights

After merge quality approval, changing `merged_hf/model.safetensors` leaves `convert_f16()` able to start the converter. `quantize()` does recheck its F16 source, but the earlier conversion lacks the corresponding merged-weight check. The independent `test_f16_conversion_rejects_modified_merged_weights_before_command` fails strictly when the converter callback is reached. Expected: reject the changed weight and relevant pinned merged inputs before conversion, preserving the quality report's input identity.

## Delivery boundary

The CLI exposes `preflight`, `merge`, `convert`, `quantize` and `compare`. No committed T17 stage-evaluation producer runs the adapter, merged HF or GGUF model and writes the `t17_execution` plus per-case T12 rows consumed by `compare_stages()`. The task document explicitly acknowledges this gap. The DEV regression tests construct those reports by hand and receive `BLOCKED` without source reviews. Thus stage deltas and approvals have a consumer interface, but the real inference evidence chain is **NOT IMPLEMENTED / BLOCKED** in this fixed version. Strict JSON and template-leakage quality across the trained candidate are **NOT RUN**. The prior untrained-base engineering smoke remains separate (Q4 failed strict JSON).

Overall T17 tool acceptance is **OPEN** on the three P1 defects and the missing stage producer. Real export and release quality acceptance are **BLOCKED** by absent upstream reviewed/trained artifacts.
