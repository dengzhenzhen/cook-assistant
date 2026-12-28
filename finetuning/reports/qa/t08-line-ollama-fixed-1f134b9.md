# T08 line evidence and configured Ollama: independent QA

- Date: 2026-12-10. DEV commits tested exactly: `b3c87ae197fab50a61145f7909dafa1dc37dea7a`, budget fix `a06a6aa1f0802e882eb499890c4f4b7631cfdf38`, and final local error-message fix `1f134b937a10423e83b9741629b51d2d0452ea86`. Cherry-picked QA commits: `da4e342`, `bdf17bf`, `3d2872b`.
- Result: **PASS for the new T08 line-evidence/Ollama tool contract in simulated offline tests. T08 as a whole remains BLOCKED/NOT RUN** for the real 100-pair teacher comparison, live calibration, model output quality and teacher selection. No new open functional bug was found in the tested scope.
- The QA worktree has a pre-existing unrelated modification to `frontend/mobile/android/gradlew.bat`; it was neither staged nor modified for this QA work.

## Independent evidence

| Scope | Result | Evidence |
| --- | --- | --- |
| Raw Unicode offsets | PASS | Self-authored Han/emoji/combining-character source with CRLF: resolved `start:end` slices the original Python Unicode string exactly. A quote repeated across lines resolves to its cited line. |
| Invalid line references | PASS | Zero, negative, out-of-range, boolean and float line numbers; absent, repeated-on-line, blank, cross-line and extra-key quotes all fail closed. At pipeline level, malformed line answers leave one archived raw attempt and a failed label stage, without a candidate. |
| Source support and T07 conversion | PASS within T07 rule scope | Canonical line spans are checked against raw source before direct/layered conversion; existing T07 QA and DEV tests reject unsupported amount/duration, unknown refs, cycles and resource double counting. Complex semantic necessity of dependencies and continuity remains T09/T10 review work. |
| Raw versus canonical provenance | PASS | Local fake Ollama response preserves exact raw answer and SHA256 in `teacher_attempts`, converts `{line,quote}` to T07 spans in candidate `output`, and keeps `training_eligible:false`. T10 LIVE replay helper reconstructs canonical output from the archived raw answer; tampered output, attempt ID or prompt hash fails. Simulated rows were temporarily marked LIVE *inside a disposable test database solely to exercise the binding helper*; this does not prove a real LIVE review. |
| Explicit Ollama configuration and cost gate | PASS | Pinned model name/digest and line protocol are required; `GET /api/tags` must match before `/api/chat`. The zero-call budget prevents even the model probe and no DeepSeek request is made. A configured local fake transport receives Ollama's `think:false`, `format:json` payload. |
| Credential and reasoning hygiene | PASS in tested paths | A fake `COOK_DEEPSEEK_API_KEY` is not placed on Ollama requests; a fake HTTP 500 body containing an API-key sentinel is not archived. Existing T08 tests keep reasoning content out of archived answers and preserve opt-in/budget gates. |

### Commands and limits

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_teacher.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/qa/test_t08_line_ollama.py finetuning/tests/test_gold_review.py finetuning/tests/qa/test_t10_gold.py
116 passed in 11.89s; exit 0.

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_output_contract.py finetuning/tests/qa/test_t07_output_contract.py finetuning/tests/qa/test_t08_line_ollama.py
96 passed in 1.90s; exit 0.

/root/cook-assistant/finetuning/.venv/bin/ruff check finetuning/tests/qa/test_t08_line_ollama.py finetuning/src/recipe_distillation/teacher.py finetuning/src/recipe_distillation/teacher_line_evidence.py finetuning/src/recipe_distillation/gold_review.py finetuning/scripts/teacher_candidate.py
Ruff 0.14.5: All checks passed; exit 0.
```

An initial test of `b3c87ae` alone gave 90 passed and 6 failures because an existing QA test matched the old local-provider error message; all six still rejected unsafe local URLs. DEV restored that message in `1f134b9`, and the final combined run above passes without weakening the existing QA assertion. The independent test's first draft also used a zero-cost budget without setting the per-call price to zero; correcting that fixture made it exercise the intended path. These intermediate failures are not recorded as unresolved product bugs.

`command -v ollama` found no executable in the QA environment. Real local inference was therefore **NOT RUN**; no model was downloaded, no live endpoint or paid API was called. User-configured Ollama may use an explicit HTTP(S) origin; the separate legacy `local` provider retains its loopback `/v1` rule. This QA does not claim a remote origin is safe for private source text. T06 real human calibration, T08 100 matched real teacher outputs and T10 human gold review remain external gates.
