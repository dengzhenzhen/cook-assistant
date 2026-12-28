# T23 阶段 2 工程提交 `646fc8c` 独立 QA

- 固定业务提交：`646fc8c6cbb3fae2f771237ba305db8d8cb3fb9e`；QA cherry-pick `ce9e9b0`。仅检查离线文件、tokenizer/掩码与既有 0.6B 回归；未启动 optimizer、真实模型推理或 API。
- 工具局部结论：**PASS with untested native loader**。T23 阶段 2 真实 Gold 基线与 0.8B 训练仍 **NOT_RUN / BLOCKED**。

## 实测

1. `verify_qwen35_text_files` 对主工作区完整固定 Qwen3.5-0.8B 文件/profile 验证通过；权重分片 SHA 与 profile 一致。独立读取 safetensors header，488 个权重键与 index 精确一致，12 个 LoRA 目标模块名都出现在实际权重键中。此为文件/名称证据，未证明这些模块在运行时均为 `torch.nn.Linear` 或可训练。
2. 使用本机固定 0.8B tokenizer 与真实 Qwen3.5 模板验证 `mask_qwen35_answer`：system/user/空 `<think>` 前缀及模板尾部 labels 为 `-100`，仅答案 token 与 EOS 参与 loss；用户原文包含 `assistant` 字样不改变边界；超长拒绝。此 tokenizer 局部测试在现有 Transformers 4.57.3 环境完成，**不等于**锁定 5.3.0 下的原生文本模型加载验证。
3. `COOK_DISTILL_T23_MODEL_DIR=/root/cook-assistant/finetuning/models/qwen3.5-0.8b COOK_DISTILL_TOKENIZER_DIR=/root/cook-assistant/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t23_training_stage2.py finetuning/tests/test_t23_training.py finetuning/tests/test_pilot_training.py finetuning/tests/test_pilot_runner.py` → **24 passed**。`finetuning/.venv/bin/ruff check` 针对新增 QA 测试及四个变动业务/开发测试文件 → **All checks passed**。首次未设 `COOK_DISTILL_TOKENIZER_DIR` 时旧 0.6B 测试因 QA checkout 没有模型目录 1 fail；给定已恢复的主工作区 tokenizer 后 24 pass，不是行为缺陷。

## 可复现未完成边界

- `run_pilot` 默认 `preflight_fn=pilot_training.preflight`，后者仍固定读取 `environment['student']` 和单文件 `model.safetensors`；`run_pilot.py` 也没有 0.8B 选择参数。新增 `load_qwen35_text_tokenizer`/`mask_qwen35_answer` 只可通过调用方注入，`NativePilotEngine._load_base` 仅在预检 report 的 `model.loader` 已是 `qwen35_text_transformers_5_3` 时走新分支。当前提交尚无生产调用链能生成该 report。**这是本阶段首个工程提交的接线缺口，不能把局部 helper PASS 记为 0.8B pilot 可运行**；后续需保留 T10/T11/T12/T15 完整资格和预算门。
- `/tmp/cook-t23-recovery-venv` 在验收时尚无 Transformers/TRL/PEFT，固定 5.3.0 原生 `Qwen3_5ForCausalLM` 加载、LoRA 实例化、adapter 保存/重载均未运行。主工作区 0.6B 权重仍未完成，因此本轮 0.6B 回归只覆盖 tokenizer/配置/控制流，没有实际模型加载。
- Gold/训练样本/目标 CPU/成本真实证据仍为 0；任何自编测试和权重 header 都不提供阶段 2 质量或训练结论。
