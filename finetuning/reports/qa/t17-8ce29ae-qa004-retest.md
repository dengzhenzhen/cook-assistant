# T17-QA-004 fixed-version independent retest

Fixed DEV commit `8ce29ae6f69511e9f60d16715db9733804795f13`, integrated in the independent QA worktree as `e00a62c`. This follows `t17-b6ba87a-retest.md`. All QA inputs are self-authored; no target trained adapter or reviewed Gold was evaluated.

## Result

- T17-QA-004 **closed for the local runner and audit consumer**. The original strict xfail was removed without changing its mismatch assertion. A mocked llama-server response that echoes a different prompt now returns `inference_failed` and no successful content. An exact echoed prompt returns content and equal sent/server prompt SHA values.
- Independent audit replay: a synthetic F16 stage row with correct prompt hashes produces a `BLOCKED` comparison because source review is absent. Changing its persisted local prompt SHA and recomputing the row-file SHA still fails with `persisted GGUF prompt differs`; the audit rerenders the prompt from pinned tokenizer files, request and route. This tests content binding in addition to file integrity.
- The older T17-QA-001/002/003 strict regressions and cross-route, simulated-stage and CLI rejection cases remain passing.
- Command: `PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t17_export.py finetuning/tests/test_t17_regression.py finetuning/tests/test_t17_stage_run.py finetuning/tests/qa/test_t17_export_evidence.py` → **22 passed**. Locked Ruff 0.14.5 on changed T17 source, script and test files → **passed**.

## Scope

This verifies a bounded mocked response and a self-authored persisted row. MAIN recorded a separate real Q5 untrained-base echo check at `8db3595`; this independent QA did not rerun that model. Real trained candidate merge, four-stage GGUF export, 300+ human-reviewed Gold comparisons, source support audits and target CPU quality remain **NOT RUN / BLOCKED**. T17 tool checks for the four reported defects pass; full T17 acceptance remains blocked on upstream artifacts and genuine stage measurements.
