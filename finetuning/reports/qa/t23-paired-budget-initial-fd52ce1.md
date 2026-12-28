# T23 两模型两路线共用预算首验：`fd52ce1`

- 固定业务 SHA `fd52ce1f4d672b2e9b919a2bcf2de4f3f94e9acb`，QA cherry-pick `2dc2615`；唯一任务文档冲突保留 QA 既有已集成文本，七个业务/测试/模板文件精确取固定提交。只做自编/离线工具验证；真实 Gold、完整 adapter、GPU 训练和质量矩阵仍 **NOT_RUN / BLOCKED**。
- 旧 T23-MATRIX 预算 P1 的单审批单路线问题已按工具契约关闭：新 v3 审批明确 direct/layered 各一试验、每模型合计两试验；共享 `.t23-trials` 以模型和路线分四个 receipt。同一审批四个 model/route 组合均可保留，重复版本和并发同格拒绝，resume 绑定原目标及 preflight。严格 0.6B T15 原入口未放宽；新增独立 T23 strict CLI 复用原严格 architecture preflight，再加同一双模型预算身份。

## T23-MATRIX-QA-003（P1，OPEN）：非完整 pilot 可冒充合格四路线训练证据

- 最小自编反例：一个 v3 审批下四个各自合法 route/model/target receipt，四份 `pilot-run-manifest.json` 各仅含 `real_model_training=true`、`execution_scope=FULL_PILOT`、route、可重算 preflight SHA、10 秒/0.1 USD 和 `trainer.adapter_model_sha256`；**没有** `train_rows`/`validation_rows`、训练或验证 loss 曲线文件/hash、`reload_binding`/生成 token、adapter config/hash。T16 finetuned 运行 manifest 的 pilot/adapter SHA 声明同步指向这些自编文件。`_verified_trials` 返回 `trial_evidence`，没有拒绝。独立 QA 用例 `test_matrix_rejects_four_pilots_without_training_curve_or_adapter_reload` 目前为 **strict xfail**，不能记作工具全通过。
- 影响：比较报告可以把仅自报 flag + receipt + 哈希的空训练材料当成“四个实际 FULL_PILOT”，破坏同数据训练和等额成本证据。即使 T16 生产者可能另行加载某个 PEFT adapter，当前消费者仍未证明 T15 完整训练、验证/重载结构；自编 fixture 不是外部真实训练证明。
- 已有校验参考：T17 `preflight` 内联核 `train_rows>=2000`、validation rows、完整 adapter safetensors/config、训练/验证曲线文件及 SHA、重载绑定/生成 token（`t17_export.py` 约 103–160 行），但该预检同时硬绑定严格 0.6B 与最终 Gold/导出流程，不能直接拿它认证 0.8B；当前没有独立的跨模型完整 pilot validator。后续应抽取/复用等效结构门并维持模型特定 pin，不以外部身份签名或 Toy 训练替代。

## 已测范围

- `finetuning/tests/test_t23_matrix_budget.py` 等 T23/T15/T16 定向连同既有 QA → **60 passed、3 skipped**（本轮未把三项资源依赖 skip 记为实测通过）；变动业务/脚本/开发测试 Ruff → **All checks passed**。新增 QA v3 一审批四 receipt/重复拒绝、跨审批 pilot 身份、NaN 费用拒绝 → **3 passed、1 strict xfailed**。
- `run_t23_strict_pilot.py` 与 `run_t23_qwen35_pilot.py` 使用存在的固定 config/profile、缺失 T10 Gold 时均 exit 2 `T10 frozen gold manifest is absent`，两个输出目录均不存在。基于自编 fixture 的正向 reservation/consumer 可达不等于两 CLI 正式完整训练；缺真 Gold/2k/人审/审批，未启动模型或 optimizer。
- `_verified_trials` 核同一批准文件/hash、两模型各两 route、T15 pack/Gold/rules/config/预算字段相等、单 route 与模型合计时间费用 cap、receipt 的目标/preflight、T16 记录的 pilot/adapter SHA；跨审批、非有限费用的独立负例均拒绝。仍需 QA-003 完整产物结构和热账本/实际花费一致性证明后，才能称真实等额试验可审。
