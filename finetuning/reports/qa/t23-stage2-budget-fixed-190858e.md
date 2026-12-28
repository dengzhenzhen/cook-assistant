# T23 阶段 2 固定预算与文本训练工程 QA

- 固定业务链：`646fc8c` → `c3f5d1b` → `0394059` → `190858e`；QA 对应 `ce9e9b0`、`334ceaf`、`9e4999f`、`dc1f4cc`。`c3f5d1b` 任务文档与 QA 既有集成文档冲突，QA 分支保留既有文档；受测业务、锁与 CLI 文件取固定提交。
- 结论：**离线工具局部 PASS**；T10 Gold、两模型真实配对基线、GPU 训练、adapter 保存/恢复、质量及目标成本均 **NOT_RUN / BLOCKED**。本轮未创建 optimizer、未下载、未发送 API 请求。

## T23-STAGE2-QA-001：冻结试验次数可重用，已关闭

- 原版 `c3f5d1b`：自编合法 `t23-stage2-budget-1` 审批设 `max_trials_per_model=1`，连续调用 `_comparison_budget` 两次均返回通过（实际输出 `accepted_trial 1 1`、`accepted_trial 2 1`）。生产 `run_pilot` 以不同 `version` 创建各自输出和热预算，原审批没有跨版本占用记录；同一额度可重复用于完整 0.8B pilot。严重性 P1，未启动实际训练。
- `0394059`/`190858e`：批准路径下共享 `.t23-trials` receipt/非阻塞文件锁，在训练引擎构造前保留完整试验；并发和另一版本拒绝，恢复必须匹配目标及 preflight hash。新版 `t23-stage2-budget-2` 要求 `approval_path` 与解析后的当前路径一致，启动时重读审批并核其身份 hash；复制到另一目录或改写后不可另起试验。独立 QA 对并发、第二目标、同目标恢复、错目标恢复、复制/篡改及未冻结/布尔/NaN/错误 profile 均严格断言通过。旧 v1 审批不再符合新版门。

## 其他实测与范围

- 固定 0.8B 目录的文件/profile/hash、488 个 safetensors 键与 index、12 个 LoRA 目标名及真实 tokenizer 前缀/答案/EOS mask 已通过前轮 QA。此次在锁定 Python 3.10、Transformers 5.3.0、Torch 2.5.1、TRL 0.27.0、PEFT 0.18.0 的独立环境，实际加载 `Qwen3_5ForCausalLM`（752,393,024 参数，无 `visual`），注入 12 组目标的 LoRA（10,822,656 可训练参数），对自编 30-token 消息仅做一次 CPU `no_grad` 前向：loss `1.492264747619629`、logits `(1, 30, 248320)`，退出码 0。此值仅证明依赖/API/张量形状兼容，不代表训练收敛或菜谱质量；未加载视觉组件。MAIN 后续 `ba41154` 的工程 smoke 脚本/收据只读核对为同类 CPU forward 证据，未并入本轮固定业务目标。
- 无 Gold 的真实 CLI 参数入口返回 exit 2、`T10 frozen gold manifest is absent`，输出目录不存在，模型和 optimizer 未进入。预算模板默认 `BLOCKED_NOT_FROZEN`；同一 config、同一 pack/Gold、两基线、来源审核及批准绑定由 `preflight_qwen35` 调用 T15/T23 旧门。没有真实 Gold 和审批，未执行正向 full pilot；自编批准 fixture 只验证工具约束。
- `COOK_T23_TOKENIZER_DIR=/root/cook-assistant/finetuning/models/qwen3.5-0.8b COOK_DISTILL_T23_MODEL_DIR=/root/cook-assistant/finetuning/models/qwen3.5-0.8b COOK_DISTILL_TOKENIZER_DIR=/root/cook-assistant/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t23_stage2_budget.py finetuning/tests/qa/test_t23_training_stage2.py finetuning/tests/test_t23_training.py finetuning/tests/test_pilot_training.py finetuning/tests/test_pilot_runner.py` → **35 passed**。相同变动源与 QA 测试的 Ruff 0.14.5 → `All checks passed`；`UV_CACHE_DIR=/tmp/cook-t23-lock-cache uv lock --project finetuning/comparison --check --offline` → 84 packages resolved / exit 0；独立环境 `uv pip check` → 82 compatible packages / exit 0。
- 0.6B 回归限于旧 tokenizer、配置、runner 控制流；本机 0.6B 完整模型权重不可用，本轮未做其真实加载。0.8B CPU 前向也没有运行 GPU/优化器、adapter 保存与重载。第二路线真实公平试验及完整 T23 四组矩阵仍未验证。
