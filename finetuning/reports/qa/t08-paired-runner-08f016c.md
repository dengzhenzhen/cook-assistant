# T08 100 例配对运行器独立 QA

DEV 固定提交 `08f016c`，QA 工作树取为 `541522c`。范围：无网络准备、100 例输入证明、断点恢复、预算耗尽分类、输出文件篡改和指标完整性。**结论：FAILED（两项验收缺口）**。未调用真实教师、付费 API 或下载模型。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --tb=short finetuning/tests/test_paired_experiment.py finetuning/tests/qa/test_t08_paired_runner_qa.py` → **7 passed，2 strict xfailed**。严格 xfail 是下列未修复缺陷，不能当作通过。QA 自编 100 例，`prepare()` 不调用 executor，保留两组各 100 的分母及 0 已记录。中断后重启不重复已落盘的成对请求；`budget_exhausted` 归为 blocked 且不虚构 token 或金额，其他验证错误归为 rejected。

## 缺陷

### T08-PAIR-QA-001 — P2 — 准备阶段未验证证明内容

- **任务/提交：** T08 / `08f016c`（QA `541522c`）。
- **复现：** 自编 100 条 clean JSONL 和逐条一致的 plan，证明文件仅含 `{"format_version":"not-a-t06-proof","signed":true}`；把该文件哈希填入 plan。调用 `load_pinned_plan(plan, proof, clean)`。
- **预期：** 拒绝非 T06 人工校准证明及未获证明授权的 100 例，不能宣称证明绑定已准备。
- **实际：** 接受 plan，仅比对 proof 文件 SHA-256，没有解析/验证 T06 格式、签署、队列和入选来源。`test_prepare_rejects_self_consistent_but_invalid_calibration_proof` 严格 xfail。
- **日志/建议/状态：** 测试输出 `2 xfailed`；调用 `_calibration_sources` 等现有 T06 校验后再核对计划集合，或清楚区分未验证准备状态与已核验执行状态。**OPEN**。实际 `--execute` 在 TeacherPipeline 构造时另行校验证明，但准备清单会先接受伪证明。

### T08-PAIR-QA-002 — P1 — 已保存结果可改写候选与费用指标

- **任务/提交：** T08 / `08f016c`（QA `541522c`）。
- **复现：** 完成自编 100×2 结果后，编辑 `outcomes/000-deepseek.json`，保留 `case_key`、provider、index，将 `status` 从 rejected 改为 candidate、`estimated_cost_usd` 从 0.01 改为 999999；调用 `PairedRun.summary()` 或恢复执行。
- **预期：** 检测结果行与记录尝试/数据库证据不符并拒绝汇总，避免候选率和成本被文件改写。
- **实际：** `_verify_outcome` 仅核对样本键、provider、index 和合法状态集合；汇总直接计入伪造候选与金额。`test_resume_rejects_status_and_cost_rewrite_with_same_case_key` 严格 xfail。
- **日志/建议/状态：** 测试输出 `2 xfailed`；将每行结果与 T08 task/attempt/label 及 T19 预算或不可变收据重放绑定，并校验非负有限数值。**OPEN**。

## 限制

本轮未构造完整 T06 已签署证据库或真实 HTTP 环境；正常分支由自编内存 callback 验证。真实提供商网络中断后的远端是否已收费，不能由本地原子结果写入单独证明；需结合 T19 持久预算和真实账单核对。
