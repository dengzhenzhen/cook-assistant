# T23 0.8B 导出阶段首验：`6ba499e`

固定 DEV `6ba499e80e3afc6f53a814758e6b30d349352256`，QA cherry-pick `3af5578`。只验已提交的 F16/量化、阶段运行与回归接口；没有真实 Gold/训练 adapter/人审，未运行实际模型导出或推理。自编 T17 病例改为 T23 产物格式仅作控制流反例，不构成质量证据。

## 缺陷

- **T23-EXPORT-QA-001（P1，OPEN）**：上版首验所报最终候选缺 T16 验证冻结和质量 assessment 门。`6ba499e` 未改 preflight 参数或该决策校验，原 strict xfail 保持；仅新增阶段转换批准不能补足合并前候选选择门。
- **T23-EXPORT-QA-002（P1，OPEN）**：T23 阶段比较无条件读取旧 `t17_execution`，导致正常 T23 快照在比较阶段崩溃。最小反例从现有 T17 自编一病例 adapter/merged 报告复制**生产者实际键** `t23_execution`，改导出版本与 runner SHA；T23 `_snapshot()` 已校验该键，但复用的 `t17_regression.compare_stages()` 第 165 行仍取 `snapshot[0]["t17_execution"]`，触发 `KeyError: 't17_execution'`。第 177 行总结配置也硬读旧键。预期使用参数 `execution_key` 贯穿快照、执行比较和总结，使缺真人审核时返回 `BLOCKED` 并保留 N=1，而非抛异常。独立用例为 strict xfail；以 `pytest --runxfail` 复现明确 KeyError。此缺陷阻断 adapter→merged、merged→F16 的报告生成与后续人工阶段批准。

## 已验证范围和限制

- 新 T23 阶段代码有独立 `t23_execution`、本地文本模型/默认非思考模板、固定 Gold/源和 artifact hash 检查；模拟 runner 标 `SIMULATED`，真人审核模板拒绝它。F16/量化入口先要求阶段质量报告和单独人工批准，再检查变动的 merged/F16 文件及固定转换工具。缺证据时命令 spy 未触发；本轮仅验证失败控制流和字段接线，**未验证真实质量通过路径**。
- 旧 T17 0.6B 导出、阶段运行/比较与独立 QA 用例均通过，原严格入口未被 0.8B 新路径替换。
- 命令：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t23_export_preflight.py finetuning/tests/qa/test_t23_export_stages.py finetuning/tests/test_t23_export.py finetuning/tests/test_t17_export.py finetuning/tests/test_t17_regression.py finetuning/tests/test_t17_stage_run.py finetuning/tests/qa/test_t17_export_evidence.py` → **30 passed、2 strict xfailed**。上述新 002 单例以 `--runxfail` 执行 → **1 failed，KeyError**（预期反例）。新增/改动源码、脚本和测试 Ruff → **All checks passed**；`git diff --check` 通过。

真实 Gold、四路线训练、0.8B 合并/F16/Q8/Q5/Q4 及其质量和目标 CPU 评测继续 **NOT_RUN / BLOCKED**。工具因两项开放 P1 不能标通过。
