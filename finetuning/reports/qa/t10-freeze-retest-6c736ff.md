# T10 冻结一致性独立复测：DEV 6c736ff

- 日期：2026-11-19；固定修复 DEV `6c736ff`，QA cherry-pick `9f36fbb`；此前 attempt/仲裁修复 DEV `90e2943` 已独立复测。
- 结论：**T10-QA-003/P1 CLOSED**，QA-001/002 保持 CLOSED；**T10-QA-004/P2 OPEN**。因此 T10 工具局部仍未全过，T10 整项仍 **BLOCKED**：真人 Gold、双审和 T06 真人校准均为 0。没有真实教师 API 或模型调用。

## 固定版证据

- 以 300 条**仅结构有效的合成 name-only**记录让实际 `audit()` 返回 ready 后，在它返回与 `freeze()` 第二次读取之间改写审核 JSONL。新版本在创建目标目录前以 `review records changed after audit` 拒绝，目标目录不存在；QA-003 原 xfail 已撤除。
- 另用单条自编格式 fixture 并只在测试中覆盖 readiness，检查冻结**序列化**：Gold 行 `review_record_sha256` 对应审计输入行，exclusion 保留 request/source/family，manifest 的 `review_records_sha256` 与 `source_review_sha256` 均等于同一份审计字节；Gold/exclusion 文件哈希和行数与 manifest 一致。该正例明确绕过真实门槛，**不是可发布 Gold**。
- QA-001/002 邻近回归：无 LIVE 教师尝试、旧 `transport_mode=NULL`、模拟行、11 类候选/attempt 元数据不符均拒绝；关键依赖/连续组无关仲裁、retain/drop 与最终标签矛盾均拒绝。

## 仍开放：T10-QA-004 / P2

T10 目前只核 strata 名称属于五个枚举。完全无来源、`source_not_found` 的 name-only 拒答，仍可自报 `normal`、`continuous` 并计入覆盖；300 条同类合成记录只需首条填五类，`audit()` 即 `ready_to_freeze=true`。这会虚增正常全文和连续操作的覆盖数，与 T10 原始分层要求冲突。需对 source/request/最终状态与类别做基本相容性检查；审核者身份真实性仍由外部流程负责。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t10_gold.py finetuning/tests/test_gold_review.py finetuning/tests/test_teacher.py --tb=short
→ 66 passed, 1 xfailed in 8.81s（唯一 xfail 为 QA-004）。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src/recipe_distillation/gold_review.py finetuning/src/recipe_distillation/teacher.py finetuning/tests/test_gold_review.py finetuning/tests/qa/test_t10_gold.py
→ All checks passed!。
```

所有例子是本地自编结构 fixture；不会用这些结果主张真人审核完成、真实来源质量或训练/RAG 排除消费端已验收。
