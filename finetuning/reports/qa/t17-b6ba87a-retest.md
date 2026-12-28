# T17 fixed-version independent retest

Fixed DEV commit `b6ba87a7ee04ac6a45f6601fe20e5fa894b40f15`, integrated in the independent QA worktree as `acf7a5c`. The initial report is `t17-03ee682-initial.md`; the planned cases are in `t17-retest-design.md`. Tests use self-authored files, Toy runner callbacks and local fake responses. No target adapter, reviewed Gold, real model merge or CPU quality run was performed.

## Results

- Targeted command: `PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t17_export.py finetuning/tests/test_t17_regression.py finetuning/tests/test_t17_stage_run.py finetuning/tests/qa/test_t17_export_evidence.py` → **18 passed, 1 xfailed**. The one strict expected failure is new T17-QA-004 below.
- Locked Ruff 0.14.5 on all changed T17 source, CLI and test files → **passed**.
- T17-QA-001 **closed for the one-arm bypass**: the old xfail was removed. A matrix reduced to one arm, with assessment and selection hashes recomputed to match the changed JSON, is rejected as lacking verified T16 four-arm Gold snapshots. This negative fixture mocks upstream `compare`/`assess_final`; a real recomputation with genuine four-arm outputs remains NOT RUN.
- T17-QA-002 **closed for missing snapshot evidence**: the old xfail was removed. Stage approval without `evidence_paths`/`stage_manifests` now fails; the implementation reruns `compare_stages()` from referenced snapshots and requires equality to the approved report. No real human approval was tested.
- T17-QA-003 **closed for modified merged weight**: the old xfail was removed. Changing `merged_hf/model.safetensors` after the approved manifest is rejected before the converter callback. The fixed code also rechecks the recorded merged files.
- A direct T15 pilot with the selection changed to `layered` is rejected before merge. Stage comparison rejects `SIMULATED` evidence scope and a report claiming the wrong route; CLI `review-template` exits 2 without creating a worksheet for a simulated stage. The producer stores a single selected route, not two routes in one stage report. Its actual model loading is untested.

## New open defect

### T17-QA-004 — P1 — GGUF server prompt echo is not checked against the sent prompt

`_GGUFStageRunner.__call__()` renders a non-thinking prompt and records its SHA, then separately records `body["prompt"]` SHA from llama-server. It never compares the two. `t17_regression._snapshot()` requires both hashes to be strings but does not require equality. A local fake server response with a different echoed prompt returns successful content/usage, so the stage could be scored as the same case while the server actually saw a different input. The strict regression `test_gguf_runner_rejects_server_prompt_different_from_rendered_input` expects an inference error; actual result is success. No socket or target model was used. Expected: reject or clearly mark the row failed when the server's echoed prompt differs from the rendered input, and require that binding when consuming successful GGUF rows.

## Scope

The fixed version adds `run-stage` for adapter, merged HF and GGUF, with selected-route model loading, fixed Gold order, source-free request-only input, frozen hash checks, local offline server settings, and explicit `SIMULATED` vs `REAL_LOCAL_EXECUTION` markers. Those production paths were inspected and their bounded Toy/negative checks passed; actual model loading and the per-stage 300+ reviewed-case quality/latency deltas are **NOT RUN**. The strict source review workflow remains pending. The earlier untrained-base Q4 engineering smoke still fails strict JSON and cannot qualify a trained candidate.

T17 tool acceptance is **OPEN** on T17-QA-004. Full export/quantization quality and candidate selection remain **BLOCKED** on missing real T15/T16/Gold artifacts and measurements.
