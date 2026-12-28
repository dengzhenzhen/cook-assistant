# T08 校准证明独立复测：DEV 709fb50

- 日期：2026-11-18；固定修复：T08 DEV `ffe4e0f`、`057a26f`、`709fb50`，QA cherry-pick 依次为 `6e042e8`、`5b18d7f`、`6ee6f7e`。
- 结论：**T08-QA-002/P1 CLOSED**，此前 QA-001/P2 继续 CLOSED。教师工具的 Mock 和校准门局部 QA 通过；T08 整项仍 **BLOCKED**，因为 T06 100 对真人校准、真实 100 条同原文双教师配对、逐字段误差统计和教师选型全部 **NOT_RUN**。没有真实 API、27B 模型运行、付费调用或可训练标签。

## 校准门复测

- 原仅含自报 `human_reviewed_pairs:100`、`threshold_human_calibrated:true` 和 `reviewer_ids` 的 JSON 现在被拒绝，且未创建 teacher_attempts 表。
- 自编、仅用于 QA 的完整附件通过门校验：15 个自编 source/clean 记录组成 100 个不同 pair，配套 T06 queue/clean/manifest/provenance 文件哈希、逐对标签和审核声明。此正例只说明校验器能接受结构一致的附件；`synthetic-only` 字段和人工签收均为测试数据，**不算真人审核**。测试只构造 pipeline，内存 transport 设置为任何请求都抛错，实际模型调用 0 次。
- 12 种独立破坏场景均在构造时拒绝，且不创建尝试表：审核记录少于 100、重复 pair、错误 source version、不支持的标签、`human_reviewed=false`、空 reviewer、未签收、错误决策哈希、错误 clean 文件哈希、错误 queue 文件哈希、错误 manifest 哈希、错误误合并统计。
- 构造后改动当前 T06 clean 阶段文本，`run` 在模型请求前拒绝与校准 clean 哈希不符的 source。前次 T07 A/B、证据/版本缓存、超时恢复、无思考归档、预算和 loopback 断言继续通过。

## 验证

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t08_calibration.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/test_teacher.py --tb=short
→ 54 passed in 8.56s。

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t05_budget_boundaries.py finetuning/tests/qa/test_t05_collection.py finetuning/tests/test_collection.py finetuning/tests/qa/test_t08_calibration.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/test_teacher.py --tb=short
→ 125 passed in 14.93s。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src/recipe_distillation/collection.py finetuning/src/recipe_distillation/teacher.py finetuning/scripts/teacher_candidate.py finetuning/tests/test_collection.py finetuning/tests/test_teacher.py finetuning/tests/qa/test_t05_budget_boundaries.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/qa/test_t08_calibration.py
→ All checks passed!。
```

代码核对附件与数据库及版本哈希，不能凭代码认证声明中的人员是否真的审核。真实签收、原文质量与配对实验是外部验收关卡；当前仓库尚无该证明。自编正例不能替代它，也不能让模拟标签进入训练。
