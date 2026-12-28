# T13 检索索引固定实现独立初验：DEV 8441ea6

- 日期：2026-11-19；固定 DEV `8441ea6`，QA cherry-pick `f87761f`。自编文档/查询、内存 SQLite、无真实模型/网络；真实 Gold 0、真人批准 Recipe 0、外部标注 100 查询 0。
- 结论：**工具局部 FAIL，T13 整项 BLOCKED**。下列三个反例均为独立严格 xfail，未以自编数据宣称检索质量。

## 缺陷批次

| ID / 严重性 | 复现与预期/实际 |
| --- | --- |
| T13-QA-001 / P2 | `evaluate_queries()` 的 100 查询门仅查数量、唯一性及三类标签出现。构造 1 个 alias 正例、1 个 same_name 双目标、1 个 no_result，加 97 个唯一但 `ordinary` 且 `expected_document_ids=[]` 的自编查询，全部带自报 reviewer/time，工具接受并只以 3 个相关文档算 Recall@3 分母，却声称 100 条审核查询。预期正例类需有目标；空目标应声明 no_result 并纳入该类无结果误匹配，防止类别/分母自报错位。工具仍不能认证 reviewer 真身。 |
| T13-QA-002 / P2 | `build_index()` manifest 绑定 documents SHA 和 query annotations SHA，但不绑定独立 `query-report.json` 内容；`load_index()` 只验 documents。自编结构快照改 query report 从 Recall@3=1 到 0，未改 documents/manifest，加载仍成功。预期评测报告文件 hash/count 与 manifest 一致并在加载/复核时拒绝修改。 |
| T13-QA-003 / P2 | `_words()` 未命中字典时固定吞两个汉字，会跨过下一已知词的首字。目录/食材词表含 `番茄炒蛋`、`鸡蛋` 时，`番茄炒蛋和鸡蛋` 实际切成 `番茄炒蛋/和鸡/蛋`，没有 `鸡蛋` 词项，BM25 食材命中丢失。预期未知单字“和”不吞掉后续最长已知词“鸡蛋”。 |

## 已通过与未运行

- 中文无空格已知词最长匹配、精确目录别名优先、同名两候选 `ambiguous_exact_name`、无关名空结果；自编片段 `start/end/text` 与 raw 原文一致、携带 source/version/family/hash。
- DEV 自编回归覆盖 T10 单条审核路径的 Gold source/family/hash 与无来源目录等价查询排除，runtime 用途可不带 Gold 但仍需单条 approved 审核；旧快照不可覆盖，新版本删源/更新版本后新索引无陈旧记录，documents 被改会拒绝加载。此类测试的审核门被显式 Mock，不等于真实已审 Recipe。
- `experiment` 构建缺冻结 Gold 时先拒绝；100 查询门当前仍可被 QA-001 的错误类别空目标绕过，真实质量/错误匹配率未测。Gold 评测版与运行 KB 用途分离；已审 Recipe 的直接读取仍无真人数据可验。
- source-free Gold 的目录已知别名，在 **experiment** 索引应防止同名无来源请求因检索出现答案；不同 source-backed 菜谱不应仅因同名在普通训练样本中被排除，具体索引用途须在后续 T14 实测说明。当前测试不把同名视作同一个来源/做法。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t13_rag.py finetuning/tests/test_rag_index.py --tb=short
→ 6 passed, 3 xfailed in 1.17s

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t13_rag.py finetuning/src/recipe_distillation/rag_index.py finetuning/tests/test_rag_index.py
→ All checks passed!
```

真实 100 外部查询、Recall@3、错误匹配人工复核、已审运行 KB、Gold 隔离、跨来源正文质量及更新/删除后的真实数据观察均 **NOT_RUN**。
