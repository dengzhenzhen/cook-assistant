# T06 Wikibooks 格式兼容独立首验：`f5eed815`

固定 DEV `f5eed81534fcb193a192a7408e590a61e468a405`，独立 QA cherry-pick `66fd7f5`。所有输入来自本地固定候选与自编反例；未联网、未做人审。

- 新临时 SQLite 导入固定 12 条后运行清洗：**10 clean / 2 quarantine / 10 clusters / 45 待审 pair**，clean 版本 `t06-1.1`，human 0、training false。豆浆 178873 为 `multiple_recipe_titles`，皮蛋豆腐 187583 为 `missing_steps`；其余 10 条单份多步菜谱进入 clean。10 条 `raw_hash` 均与 T05 原文 SHA-256 相同，`clean_hash` 均与实际 clean 字节一致，正文只补终止换行，食材和操作未删。
- 从固定旧 SQLite 复制到临时目录重跑：原 60 与 351 分别仍为 60/60/0 和 351/351/0；`clean.jsonl`、`clusters.jsonl`、`quarantine.jsonl`、`review_pairs.jsonl` 的 SHA-256 与旧产物逐个完全相同。仅新 manifest 的运行版本及清洗规则版本变化。受信 Wiki 路由仅对严格 `https://zh.wikibooks.org/w/index.php?oldid=<正整数>` 生效；其他域名、HTTP 与额外 query 回到旧规则。该 URL 检查是格式选择，不认证外部发布者或原文真实性。
- **T06-WIKI-QA-001（OPEN，建议 P2）**：`主料：{{未展开的配料模板}}`、`主料：[[Category:食谱]]` 或 `主料：无` 加两条泛指 `#` 操作及 `2分钟`，均被判 `quarantine_reason=None`。预期 `missing_ingredients`，因为没有任何具体食材。结构化字段只检查非空与少数占位前缀，未排除模板、分类标记和“无”。三个自编反例保存为 strict xfail；这不否定固定 10 条原文的格式修复。

定向 `pytest -q -rx finetuning/tests/test_cleaning.py finetuning/tests/test_wikibooks_cleaning.py finetuning/tests/qa/test_t06_wikibooks_format.py` → **14 passed、3 xfailed**；锁定 Ruff 检相关源与测试 → **All checks passed**。真实 100 对人审为 0、阈值未校准；T06 整项仍 **BLOCKED**。
