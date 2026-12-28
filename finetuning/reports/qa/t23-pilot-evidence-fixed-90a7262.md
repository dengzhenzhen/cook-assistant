# T23 四路线 pilot 产物证据复测：`90a7262`

- 固定业务 SHA：`90a726285e30025f2dc3004ef6a9a2e83d6b80c8`；独立 QA cherry-pick：`390e66f797447cfad0bdbe7bea79b78ccfe6556e`。只用自编离线夹具，没有运行模型训练或真实 Gold 评测。
- **T23-MATRIX-QA-003（P1，CLOSED，工具结构门）**：旧四份仅自报 `FULL_PILOT`、adapter SHA、receipt 的最小反例，缺训练/验证曲线、adapter 文件、reload 和完整热账本，现在由 `_verified_trials` 拒绝；原 strict xfail 已改为普通失败路径断言。四份不同模型/路线的完整**自编格式** pilot、真实小型 LoRA safetensors、曲线文件、热账本、reload 绑定及 T16 两组执行 SHA，均可进入比较证据消费器。测试中篡改跨审批身份及非有限费用仍拒绝。
- 生产者字段对照：T15 `NativePilotEngine.train()` 输出 `adapter_model_sha256`、`adapter_config_sha256`、`training_curve_sha256`、`reload_binding`、`reload_generated_tokens`、`reload_smoke_only_not_quality`；`run_pilot()` 写 `pilot-run-manifest.json` 与 `pilot-budget-state.json`。本次新增的跨架构 `verify_real_pilot_artifacts()` 对这些持久化路径、hash、LoRA A/B tensor、曲线、reload 和累计账本逐项检查。T17 `t17_export.preflight()` 曾内联类似完整性校验，但绑定严格 0.6B 导出；不能直接作为 0.8B 比较入口。该验证只证明产物结构及相互绑定，不能认证外部训练确实发生或真人审核身份。

## 独立命令与结果

- `PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t23_paired_trials.py finetuning/tests/test_t23_matrix_budget.py` → **16 passed**。覆盖旧预算单审批四 route/model、重复预约、跨审批和非有限 spend，以及 QA-003 原反例/完整自编正例。
- 同环境运行 `test_t17_export.py test_t17_regression.py test_t17_stage_run.py qa/test_t17_export_evidence.py test_t23_matrix.py qa/test_t23_matrix_wiring.py qa/test_t23_matrix_consumer.py` → **34 passed、1 skipped**。唯一 skip 为 Qwen3.5 Transformers 5.3 锁定 tokenizer 环境要求；本次没有声称该资源用例通过。
- Ruff 检查 `pilot_evidence.py`、`t23_matrix.py`、`test_t23_matrix_budget.py`、`qa/test_t23_paired_trials.py` → **All checks passed**。

真实 Gold、人审、四次 LoRA 训练、真实 adapter reload、双模型质量及费用比较仍 **NOT_RUN / BLOCKED**。自编完整格式正例不构成真实训练资格。
