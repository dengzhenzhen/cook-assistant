# T08 native line schema v2: independent QA retest

- Date: 2026-12-11. Fixed DEV commit: `e9fb617a15504e5e860fa4582d149747b55256c2`, cherry-picked exactly into QA as `aa805e6`. Prior line/Ollama commits `b3c87ae`, `a06a6aa`, `1f134b9` remain in the tested ancestry.
- Result: **PASS for the v2 schema/prompt/hash and fail-closed tool behavior. T08 real teacher acceptance remains BLOCKED.** This QA did not operate the real model or a paid endpoint.

## Evidence

| Check | Result | Observed behavior |
| --- | --- | --- |
| Bare native Ollama schema | PASS | v2 `format` is the T07 success object itself, with no `t07_success` wrapper. `EvidenceSpan` requires `{line, quote}`. The layered ingredient `quantity_raw` and `unit` properties have separate source-copy guidance, including `一条` and `3-5g`. The configured artifact uses `t08-1.3-line-schema`. |
| Prompt and hash versioning | PASS | v2 user/system prompts explicitly forbid wrappers and split quantity/unit. Legacy `t08-1.2-line` remains accepted; its previously fixed prompt hash is `21cee37d32190610b128568765a9c968ad5dd74d5b9f9d8f745a73cc75ba84e4`, distinct from v2. Checked-in old/new config files produce the corresponding hashes. |
| Raw-to-canonical T10 binding | PASS | Both legacy and v2 fake Ollama answers are archived byte-for-byte with SHA256, then normalized to T07 spans. The T10 LIVE replay helper reconstructs each from raw answer and rejects changed canonical output, attempt ID and prompt hash. Test-only mutation of a disposable SIMULATED attempt row to LIVE exercises the binding helper; it is not evidence of a real reviewed LIVE candidate. |
| Missing evidence after HTTP 200 | PASS, fail closed | Independently supplied v2 layered responses with an explicit amount or duration but an empty evidence array produce a failed label stage, retain the raw attempt and produce no candidate. A successful HTTP response is not counted as an accepted label. |
| Unicode, CRLF, line failures, cost and redaction | PASS | Prior independent matrix remains green: exact raw offsets, repeated/invalid quote rejection, budget reservation before Ollama probe, no default DeepSeek paid fallback, and no credential sentinel in archived error data. |

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_teacher.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/qa/test_t08_line_ollama.py finetuning/tests/test_gold_review.py finetuning/tests/qa/test_t10_gold.py
123 passed in 11.13s; exit 0.

/root/cook-assistant/finetuning/.venv/bin/ruff check finetuning/src/recipe_distillation/teacher.py finetuning/src/recipe_distillation/teacher_line_evidence.py finetuning/src/recipe_distillation/gold_review.py finetuning/tests/test_teacher.py finetuning/tests/qa/test_t08_line_ollama.py
All checks passed; exit 0; Ruff 0.14.5.
```

MAIN reports that its separate real Ollama smoke received HTTP 200 twice and no wrapper, but the responses lacked evidence arrays for explicit amounts and times. QA did not receive or execute those raw live responses, so this is a **MAIN-reported real-model blocker**, not an independently measured pass or a new tool-code defect. Our offline reproduction confirms the current tool rejects that shape safely. DEV follow-up on model-facing guidance is in progress; repeat the real smoke against its next fixed SHA before claiming a usable live candidate. The 100-pair comparison, T06 human calibration and T10 human gold review remain unperformed gates.

The unrelated pre-existing modification to `frontend/mobile/android/gradlew.bat` was not staged or changed by this QA work.
