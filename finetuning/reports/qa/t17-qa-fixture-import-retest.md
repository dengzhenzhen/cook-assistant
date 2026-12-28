# T17 QA fixture import collection repair

`test_t17_export_evidence.py` now loads the two existing DEV fixture functions by their fixed file paths under `finetuning/tests`. No production code or test assertion changed. This removes reliance on whether pytest collects `qa/` or top-level tests first.

- QA-only: `PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t17_export_evidence.py` → **9 passed**.
- Full-tree collection: the same interpreter with `-m pytest --collect-only -q finetuning/tests` → **673 collected, exit 0**; no `ModuleNotFoundError`.
- Full-tree execution: `-m pytest -q finetuning/tests` → **661 passed, 3 skipped, 6 failed, 3 errors**. The failures/errors require ignored resources absent from this independent QA checkout: the pinned 0.6B tokenizer/model at the checkout's default path, and `/tmp/recipe-distillation-t23-model` plus `/tmp/t23-qa-smoke-replay.json`. They are unrelated to the collection fix. The available shared 0.6B tokenizer is at `/root/cook-assistant/finetuning/models/qwen3-0.6b`; no missing T23 weights or replay were fabricated.

The repaired T17 QA assertions remain active in both collection orders. Real T17 candidate quality remains NOT RUN.
