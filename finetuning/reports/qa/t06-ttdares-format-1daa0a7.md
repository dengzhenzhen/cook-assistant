# T06 TTDARES 纯文本格式独立首验：`1daa0a7`

固定 DEV `1daa0a70df82eb8b90e0bd4e1f0404c1c79e0bce`，独立 QA cherry-pick `6a1ca9f`。全部使用本地原文和临时 SQLite，无联网、无真人审核。

- 四篇已复核的机构正文 4052/4053/3195/2423 与已知缺料 4055 一起导入临时库，清洗得到 **5 input / 4 clean / 1 quarantine / 4 clusters**，人审 0、training false。4055 原材料栏漏里肌肉丝和辣椒丝，当前以非白名单 URL 进入旧规则并报 `missing_ingredients`；这不等于程序已检测原文中的主料漏列。
- 四篇 clean 的 `raw_hash` 与原 JSONL 正文 SHA-256 一致，`clean_hash` 与实际 clean 字节一致，正文仅补末尾换行。独立复制旧 SQLite 重跑 HowToCook 60/351，及重新导入 Wiki 12 后重跑；三组的 `clean.jsonl`、`clusters.jsonl`、`quarantine.jsonl`、`review_pairs.jsonl` 均与旧产物逐文件 SHA-256 完全一致。
- **T06-TTDARES-QA-001（OPEN，建议 P2）**：在受检 URL `...id=4052` 下，材料行仅为 `[[Category:食譜2026]]`、`{{食材列表2026}}` 或 `更多文章2026`，配两条泛指动作和导航摘要，仍被判可用。预期 `missing_ingredients`；当前仅要求材料行同时含汉字和数字，无法排除非食材标记。三个自编反例保存为 strict xfail。URL 白名单只是解析格式开关，不认证正文来自该固定页面。

定向 `pytest -q -rx finetuning/tests/test_cleaning.py finetuning/tests/test_wikibooks_cleaning.py finetuning/tests/test_ttdares_cleaning.py finetuning/tests/qa/test_t06_wikibooks_format.py finetuning/tests/qa/test_t06_ttdares_format.py` → **31 passed、3 xfailed**；锁定 Ruff 检新增源与测试 → **All checks passed**。四篇格式工具正向通过，食材证据负向门有上述假阳性；真实阈值校准、人审签收和训练资格仍 **BLOCKED**。
