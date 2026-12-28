# T10 Gold 工具独立终验：DEV 0ffcef4

- 日期：2026-11-19；固定生产版本依次为 DEV `f52fca4`、`90e2943`、`6c736ff`、`8728b19`、`0ffcef4`；最后一个在 QA 树对应 `a8a178b`。
- 结论：**T10-QA-001～005 全部 CLOSED，工具局部 PASS；T10 整项仍 BLOCKED。**以下通过只证明自编格式用例中的门控行为，不是实际真人 Gold 的验收。

## 独立复测

| ID | 固定反例与结果 |
| --- | --- |
| QA-001 | 仅把标签信封改成 `LIVE`，没有持久化 teacher attempt，仍被 `live_candidate_missing` 拒绝。旧 attempt 模式为 NULL、SIMULATED、answer hash、usage、模型、revision、prompt、采样、响应模型和 source version 不一致的成功行均拒绝。匹配的合成 SQLite 行只用于验证结构。 |
| QA-002 | 两评审关键依赖或连续组冲突不能用无关仲裁码关闭；retain/drop 决议与最终边标签矛盾时仍拒绝。 |
| QA-003 | 审核后、冻结前改审核 JSONL，冻结在创建目标目录前失败；成功序列化测试只模拟 readiness，核对同一审核字节的 hash、Gold 记录、排除清单及 manifest 文件 hash。 |
| QA-004 | 300 条自编 source-free 菜名不能自报 `normal` 或 `continuous` 凑够覆盖；首条被拒，accepted=299，`strata_missing` 阻止冻结。合法 source-free `insufficient/unseen_name` 和非成功无 Recipe 路径保留。 |
| QA-005 | 有来源的口语正文且缺明示时长，可同时为 `noisy/insufficient`、`insufficient_information/incomplete_source`；现在 accepted=1、issues 为空。QA 用例撤除 xfail，固定断言通过。 |

另外，重复输入不能增计，351 条时 20% 双审需至少 71 条且两个 reviewer ID 不得相同；未达门槛的 freeze 不产生目录。Gold manifest 标记仅供评价，排除文件含 request/source/family 绑定。T08 教师候选相关回归一并执行。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t10_gold.py finetuning/tests/test_gold_review.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/qa/test_t08_calibration.py finetuning/tests/test_teacher.py --tb=short
→ 103 passed in 15.72s

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src/recipe_distillation/gold_review.py finetuning/src/recipe_distillation/teacher.py finetuning/tests/test_gold_review.py finetuning/tests/test_teacher.py finetuning/tests/qa/test_t10_gold.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/qa/test_t08_calibration.py
→ All checks passed!
```

## 仍未满足的真实门槛

实际真人审核记录、Gold 记录、真实双人独立审核、T06 真人校准和 LIVE 教师候选均为 **0**；300–500 条真实定版、20% 双审、真实分层覆盖及真实争议仲裁尚未执行。工具只能核验记录结构和声明，不能凭 reviewer ID 证明身份或独立性。合成 fixture 与模拟 readiness 均无真人 Gold 资格。训练/RAG 下游是否实际执行排除仍须在对应消费者版本单独验收。
