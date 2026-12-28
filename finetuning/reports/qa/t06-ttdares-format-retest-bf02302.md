# T06 TTDARES 食材证据独立复测：`bf02302`

固定 DEV `bf02302658927b174731d8ea83521e2a32ff4014`，独立 QA cherry-pick `d7d94ed`。T06-TTDARES-QA-001 原三项 strict xfail 已撤：分类链接、未展开模板和导航年份文本均不再计作主材料。

临时 SQLite 导入四篇已核机构正文与 4055，共 **5 输入 / 4 clean / 1 quarantine**；四篇 raw/clean SHA 可重算，4055 报 `missing_ingredients`。4055 没有进入受检 URL ID 白名单，故此拒绝不代表工具已语义识别原页漏列里肌肉丝和辣椒丝。复制原 60、351 SQLite 及重新导入 Wiki 12 后重跑，三组 `clean.jsonl`、`clusters.jsonl`、`quarantine.jsonl`、`review_pairs.jsonl` 的 SHA-256 均与原产物逐个相同。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_cleaning.py finetuning/tests/test_wikibooks_cleaning.py finetuning/tests/test_ttdares_cleaning.py finetuning/tests/qa/test_t06_wikibooks_format.py finetuning/tests/qa/test_t06_ttdares_format.py` → **40 passed**；锁定 Ruff 检新增源和测试 → **All checks passed**。QA-001 工具边界 **CLOSED**；真人校准及训练资格仍 **BLOCKED**。
