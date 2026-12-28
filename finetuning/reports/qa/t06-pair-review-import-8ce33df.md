# T06 pair-review worksheet import: independent QA

Fixed MAIN commit `8ce33df69d8444bc34d0ba4ccf66a38173b65724`; tested the committed `finetuning/scripts/import_pair_reviews.py` directly from MAIN without reading a work in progress or modifying production code. Its working-file Git blob is `6ee6b2feae60c1e3a2cd25050503ad29249f1b20`, matching that commit. QA fixtures use temporary, self-authored pair IDs and `SELF_AUTHORED_TEST_ONLY`; they are **not human decisions, calibration evidence or approval**.

`COOK_T06_REVIEW_IMPORT_SCRIPT=/root/cook-assistant/finetuning/scripts/import_pair_reviews.py PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t06_pair_review_import_qa.py` → **6 passed**. Locked Ruff 0.14.5 on the fixed script and QA test → **passed**.

The importer rejects a header-only sheet or only blank labels without creating output; a complete row preserves every identity field from the original queue and writes one output row; changing the left version or right source ID, repeating the pair, and omitting the timezone all fail before output. A second import cannot overwrite the versioned output. This is format and binding QA only. The real 100-pair queue remains unreviewed; no actual reviewer identity or threshold calibration was validated here.
