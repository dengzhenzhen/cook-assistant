# T10 分层覆盖独立复测：DEV 8728b19

- 日期：2026-11-19；固定修复 DEV `8728b19`，QA cherry-pick `30bde23`。此前 QA-001/002/003 已修。
- 结论：**T10-QA-004/P2 CLOSED；新增 QA-005/P2 OPEN**。工具局部仍 FAIL，真实 Gold、真人双审、T06 真人校准均为 0，T10 整项仍 **BLOCKED**。

## QA-004 复测

300 条自编 source-free `retrieve_by_name/source_not_found` 记录，首条同时自报 `normal/noisy/insufficient/continuous/unseen_name`，其余只报 `insufficient`。新版本将首条标 `stratum_inapplicable`，accepted=299，报告 `strata_missing`、不能 freeze；QA-004 已撤 xfail。source-free 合法 `insufficient/unseen_name`、T01 非成功无 Recipe 的既有回归仍通过。

T10-QA-003 的 race 测试不再依赖 QA-004 的错误类别声明。它以真实 `audit()` 审一条自编格式记录，仅在测试中将 readiness 设为 true 以隔离冻结字节分支；审后改文件仍在建目标目录前拒绝。此测试绝非 Gold 资格证明。

## 新问题：T10-QA-005 / P2

有来源的口语/错字正文“西红柿炒蛋哈，鸡蛋俩，番茄一个，搁锅里炒熟。”缺明示时长。T01 合法金标准是 `insufficient_information/incomplete_source`，该条同时属于 `noisy` 和 `insufficient`；T10 8728 版却要求**所有 noisy 非成功**必须是 `multiple_recipes`，因此产生 `stratum_inapplicable` 并拒绝。原计划的 20% 噪声与 10% 缺信息类可以重叠，不能靠排除这种困难合法案例凑类别覆盖。QA 回归暂 `xfail(strict=True)`。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t10_gold.py finetuning/tests/test_gold_review.py finetuning/tests/test_teacher.py --tb=short
→ 68 passed, 1 xfailed in 8.87s（唯一 xfail 为 QA-005）。
```

全部是本地自编格式数据；真实审核者身份、分层质量和 Gold 数量未获证据。
