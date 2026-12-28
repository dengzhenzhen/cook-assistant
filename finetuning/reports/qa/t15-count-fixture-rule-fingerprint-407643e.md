# T15 count-gate QA fixture after T12 rules fingerprint

Main integration `407643e` exposed two stale self-authored T15 fixtures: their synthetic T12 baseline manifest and rows lacked the now-required `rules_provenance` / `rules_sha256`. The independent QA branch had the same `test_t15_pilot.py` content as main before this correction. Only the fixture was updated with the current fingerprint; the original source-backed type and actual-train-count assertions were preserved. No business code or training data changed.

Both affected tests now reach their intended T15 count gate: **2 passed**. The fixed Python 3.10 FT environment with pinned Qwen3-0.6B tokenizer then ran the five T15 QA/developer files (48 collected): **48 passed**, exit **0**, with three nonfatal NVML warnings. Exact output and exit receipt: `/tmp/t15-qa-48-rule-fixture.log` and `/tmp/t15-qa-48-rule-fixture-exit.txt`. Ruff 0.14.5 and `git diff --check` passed.

This validates test-fixture compatibility and offline gates only. The synthetic baseline is not a real frozen Gold evaluation; target training remains **NOT RUN / BLOCKED**.
