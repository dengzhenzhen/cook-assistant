# T06 Wikibooks 食材证据独立复测：`e35e8eb`

固定 DEV `e35e8eb8f89253e33a60960ad332ae684a7fbc8d`，独立 QA cherry-pick `2bbf1c7`。T06-WIKI-QA-001 原三项 strict xfail 已转为正常断言：未展开模板、分类链接和“无”均不算可见食材。标题下列表、方括号栏目也拒绝空/非食材内容；`[[w:豆腐|豆腐]]` 这类有可见标签的正常链接仍可用。

独立新临时库导入固定 12 篇并清洗：**10 clean / 2 quarantine / 10 clusters / 45 待审 pair**。豆浆 178873 为 `multiple_recipe_titles`、皮蛋豆腐 187583 为 `missing_steps`。10 条 `raw_hash` 与原 T05 正文哈希一致，`clean_hash` 与 clean 文本字节一致。从旧 60 与 351 SQLite 复制到临时目录重跑，`clean.jsonl`、`clusters.jsonl`、`quarantine.jsonl`、`review_pairs.jsonl` 的 SHA-256 均与旧产物逐项相同。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_cleaning.py finetuning/tests/test_wikibooks_cleaning.py finetuning/tests/qa/test_t06_wikibooks_format.py` → **23 passed**；锁定 Ruff 检源与测试 → **All checks passed**。T06-WIKI-QA-001 在结构工具边界 **CLOSED**；真人 100 对校准仍 0，训练资格仍 false，T06 整项 **BLOCKED**。
