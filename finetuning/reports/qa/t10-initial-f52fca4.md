# T10 独立 QA 初验：DEV f52fca4

- 日期：2026-11-19；固定 DEV commit `f52fca4`，QA cherry-pick `7a010e5`。本轮只用自编格式 fixture 和本地 SQLite，不将测试声明视为真人审核。
- 结论：**工具局部 FAIL，T10-QA-001/002 OPEN**。T10 整项 **BLOCKED**：真人审核 0、真实 Gold 0、T06 真人校准 0；没有真实教师候选或实际误拒率。

## 缺陷

| ID / 严重性 | 复现与实际 | 预期 |
| --- | --- | --- |
| T10-QA-001 / P1 | T03 数据库中自编候选本为 `SIMULATED`；仅将其 labeled envelope 的 `provider_mode` 字段改成 `LIVE`，把来源许可和 intake 声明改为普通许可来源。数据库没有 `teacher_attempts` 表或任何教师请求记录，`audit()` 却得到 `accepted_records=1`、逐条 `issues=[]`。外部真人身份仍需人工核实，但工具当前无法区分这种“改标 LIVE”和有可追溯教师尝试的候选。 | 审计 LIVE 候选时核对同 task 的教师尝试、模型/提示词/原文版本和非模拟证据；没有可核对记录时拒绝。 |
| T10-QA-002 / P2 | 两位声明独立审核者对关键依赖 `cut->fry` 或连续组 `hot-group` 有分歧。加入 `code=unrelated`、同 `field_path`、`decision=noop` 的条目后，审计不再报告 `critical_disagreement_unresolved`。现有逻辑仅以 `field_path` 判断分歧已仲裁，没有要求对应仲裁代码及有意义决定。 | 每项关键依赖/连续组分歧要求匹配的仲裁类型、结论和依据；无关代码不得关闭分歧。 |

3 个 `xfail(strict=True)` 是上述两项已确认缺陷的验收断言；修复后应撤除并转正常通过。测试未修改生产代码。

## 通过的合成边界

- 重复提交同一记录 300 次不能伪造 300 条 Gold：accepted 仍为 0，后 299 条各报 `duplicate_gold_input`；重复 reviewer ID 报 `duplicate_reviewer`，该无效条目不会进入双审门槛计数。
- 351 条 accepted 的双审边界需 `ceil(351×0.2)=71`，70 条报告 `double_review_shortfall`。无效审核触发的 `freeze` 不创建 Gold 目录。
- DEV 自编测试覆盖 T01 非成功结果无 Recipe、source/raw/clean/family 不符拒绝、时间戳和字段证据格式、300 下限、模拟/自编原始声明被拒以及关键依赖正常仲裁路径。T10 指引将 Gold 用途限定为评测并导出 exclusion 清单；训练/RAG 消费端尚未实现，故无法声称端到端排除已验收。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t10_gold.py finetuning/tests/test_gold_review.py --tb=short
→ 15 passed, 3 xfailed in 4.99s。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src/recipe_distillation/gold_review.py finetuning/scripts/review_gold.py finetuning/tests/test_gold_review.py finetuning/tests/qa/test_t10_gold.py
→ All checks passed!。
```

审计器能核对记录与本地来源和 schema 的内部一致性，但不能认证审核者身份、真实独立判断或授权来源。当前公开 351 条仅为单仓库未审核原文候选；不能作为 300 条已定版金标准。
