# T23 0.8B 导出两项缺陷复测：`3595585`

- 固定 DEV `cc544ca78dd928fd13fa46d8d361b721815b9259`、`35955850212d65e052390710d24c7896f230360a`；独立 QA cherry-pick `f218d15`、`b835e10`。仅自编本地证据和控制流，无真实 Gold、训练、模型导出或人工阶段审核。
- **T23-EXPORT-QA-001（P1，CLOSED，工具门）**：原缺 validation freeze/final assessment 的反例撤 strict xfail 后正常拒绝。修复会重算 validation 四组、冻结候选与 0.8B final `assess_final()`，要求保存报告相等、候选/选择一致、逐项质量门通过及选择 SHA 绑定；这些检查在固定 0.8B 模型文件验证和合并前执行。自编正向接线可通过；把已保存 assessment 和选择哈希一并改成失败质量门，仍在模型检查前拒绝；选择变更为非冻结候选也拒绝。自编评估 fixture 只证实消费者接线，实际完整 validation/Gold/真人签收仍未运行。
- **T23-EXPORT-QA-002（P1，CLOSED，工具接线）**：原一例 `t23_execution` 阶段报告经快照校验后在旧 `t17_execution` 硬读处 KeyError；撤 strict xfail 后，adapter→merged 自编病例返回 `BLOCKED`、N=1 和两条缺真人 source-audit 事项。修复将 `execution_key` 用于执行参数比对与汇总，旧 T17 默认键仍保持。此正例不满足实际 300 Gold/真人审核，不能用于阶段批准。

## 实测范围

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t23_export_preflight.py finetuning/tests/qa/test_t23_export_stages.py finetuning/tests/test_t23_export.py finetuning/tests/test_t17_export.py finetuning/tests/test_t17_regression.py finetuning/tests/test_t17_stage_run.py finetuning/tests/qa/test_t17_export_evidence.py` → **36 passed**。锁定 Ruff 检变更的 T17/T23 业务与开发/独立测试 → **All checks passed**；`git diff --check` 通过。

已固定版本的 QA-001/002 工具缺陷关闭。真实 T23 四训练产物、冻结 Gold、评估决策、0.8B 合并/F16/量化以及逐阶段质量和目标 CPU 结果仍 **NOT_RUN / BLOCKED**，不能把 36 个自编/离线测试称为实际模型验收。
