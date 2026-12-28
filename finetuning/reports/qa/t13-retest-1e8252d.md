# T13 检索索引修复独立复测：DEV 1e8252d

- 日期：2026-11-19；固定 DEV `1e8252d`，QA cherry-pick `a92a6a1`。自编来源、查询、内存/临时 SQLite；没有真人审核、真实 Gold 或外部查询质量评测。
- 结论：**T13-QA-001～003 CLOSED，工具局部 PASS；T13 整项仍 BLOCKED。**

## 严格回归

- QA-001：100 条唯一查询中 97 条 `ordinary` 却空 `expected_document_ids`，新版以 `query annotation target or class is inconsistent with index` 拒绝；空目标只可用于 `no_result`，同名异做法需至少两个目标。Recall@3 仍按实际标注目标数作分母并记录无结果假命中，不能凭格式自报 100 就证明真人查询质量。
- QA-002：QA fixture 用**实际 `build_index()`** 生产 `t13-1.1` runtime 快照与自编 100 条查询报告；只模拟外部审核前置。manifest 的 `query_report_sha256` 与文件字节一致，`load_index()` 正向读取通过；改报告 Recall 值但不改 hash、或恢复报告后删掉 manifest hash，均拒绝。测试不再使用旧 `t13-1.0` 手写快照，篡改断言未放宽。
- QA-003：`番茄炒蛋和鸡蛋` 在字典含菜名/食材时现在切为 `番茄炒蛋/和/鸡蛋`，未知单字不吞已知食材词。精确目录别名优先、同名两候选需消歧、无关名空结果及 source/version/snippet 原文切片继续通过。

DEV 自编路径回归还验证：Gold source/family/hash 与无来源已知别名在实验索引过滤；runtime KB 与实验索引用途分开；固定输入新版本重建、删除旧来源及 source version 更新后新快照无旧命中；旧版本不可覆盖，documents 被改时加载拒绝。QA 的实际新快照覆盖报告绑定，未把模拟审核产物称为已审 Recipe。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t13_rag.py finetuning/tests/test_rag_index.py --tb=short
→ 12 passed in 0.95s

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t13_rag.py finetuning/src/recipe_distillation/rag_index.py finetuning/tests/test_rag_index.py
→ All checks passed!
```

真实已审 Recipe **0**、真人 Gold **0**、外部标注查询 **0/100**；真实 Recall@3、错误匹配人工复核、跨来源/更新删除真实运行观察均 **NOT_RUN**。报告中的 reviewer ID 属自编格式声明，代码不认证真人身份。
