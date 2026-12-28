# T16 production wiring: fixed-version independent retest

Fixed business versions: `4ffbc0c` (QA integration `af44bca`) plus import-only `818d436` (QA integration `6daedd9`). This retest follows `t16-wiring-5398216-initial.md`. Every fixture is self-authored; no actual reviewed set, Gold, trained adapter, eligible index or model quality run was used.

## Result

- Targeted producer, consumer, and independent QA: **29 passed**. Command: `PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_ablation_execution.py finetuning/tests/test_ablation.py finetuning/tests/qa/test_t16_ablation.py finetuning/tests/qa/test_t16_wiring.py`.
- Locked Ruff 0.14.5: **passed** on `ablation_execution.py`, `run_ablation.py`, both DEV T16 test files and both independent QA files.
- T16-WIRING-QA-001 **closed for tool control flow**: removed strict xfail. A changed frozen model revision fails before Gold access; all four arm bindings are checked against the final run profile/decoding/index/prompt configuration before tokenizer or runner load. Synthetic validation/Gold case identity overlap is rejected. DEV's static adapter fixture also checks both route file SHA values before load.
- T16-WIRING-QA-002 **closed for paired input truth**: removed strict xfail. Different non-success reviewed outputs are rejected. An additional self-authored direct/layered fixture has equivalent initial canonical recipe, then returns a different canonical layered recipe and is rejected.
- Existing independent T16 matrix tests remain passing after adapting their synthetic manifest/row fixtures to the actual producer's execution evidence. Missing arm, changed decoding, changed Gold reference/mode/stratum, case count and validation/final separation assertions remain active.

## Scope and remaining gates

These checks establish local format and guard behavior only. Toy runners and monkeypatched converter outcomes cannot prove real LoRA training, adapter reload, human review, retrieval quality or target CPU performance. The T15/T16 adapter field names match the production manifest; relocation of a PEFT adapter whose `base_model_name_or_path` records the old local model path may be conservatively rejected by T16 even when bytes are unchanged. This portability boundary was not tested with a genuine adapter. Real four-arm experiments, source-support review and final selection remain **NOT RUN / BLOCKED** because the reviewed inputs, Gold and trained adapters are absent.
