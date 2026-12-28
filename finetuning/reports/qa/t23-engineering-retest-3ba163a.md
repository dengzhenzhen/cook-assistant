# T23 0.8B 文本工程 smoke 固定版 3ba163a 独立复验

- 日期：2026-11-20。只检 DEV `3ba163a`（QA cherry-pick `f07ef6f`），前置 T23 阶段 1 `1433b7e` 与指纹 `57ed4f0` 固定。使用已有 `/tmp/recipe-distillation-t23-model` 公开固定权重与 `/tmp/recipe-distillation-t23-venv`；**无重新下载、无训练、无付费 API**。本机 CPU 短 smoke 只证工程兼容，不是 Gold 质量或目标 CPU 性能。
- 结论：**0.8B 固定文本加载/两 token 工程 smoke 独立 PASS**；T23-QA-001 规则指纹遗漏、QA-002 输出截断丢失仍 **OPEN**（7 passed、4 strict xfailed 的邻近比较回归）。真实 Gold0、0.6/0.8 原模型基线0、来源审核0，因此完整 T23 与严格0.6B/允许0.8B选型均 **NOT_RUN / BLOCKED**。

## 独立复验内容

- `uv lock --project finetuning/comparison --check --offline` 使用固定 `/tmp` cache 成功，独立环境为 Python3.10、Transformers5.3.0、Torch2.5.1，未更动 T02 0.6B 环境锁。只读 SHA256 独立重算 `config.json`、Apache-2.0 `LICENSE`、`tokenizer_config.json`、`chat_template.jinja`、1.7GB 单分片权重及已提交 profile；全部逐项等于 profile，profile SHA 等于已提交原始 smoke。没有把文件名或模型卡字符串代替内容哈希。
- 设置 `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1`，直接运行固定 `smoke_qwen35_text.py` 到新的 `/tmp/t23-qa-smoke-replay.json`。独立重放与已提交回执在 model/revision/text class/参数量/missing/unexpected/视觉状态、生成 token IDs `[95887,1710]`、输出 `好。`、prompt 空 `<think>` 块及版本上相同。实际加载 `Qwen3_5ForCausalLM` 752,393,024 参数，missing/unexpected 0，未加载 `visual`；本次 14.897 秒、峰值 RSS 5,224,224 KiB，仅为本机工程运行数，不用于 T18 目标 CPU SLA 或模型质量。不同于提交回执的 27.846 秒是正常本机重复耗时变化。
- 真实本地 0.8 tokenizer 默认文本模板（不传 Qwen3 `enable_thinking=False` 参数）在自编短请求上出现**空** `<think>\n\n</think>`；本次仅两 token 生成不含思考正文。该单例不足以认证复杂 Gold 输入的普遍非思考行为。
- `compare_frozen()` 现在要求 0.8 smoke 的固定 status/model/revision/text class/无视觉/missing-unexpected=0/Transformers5.3及 profile/权重/tokenizer/template SHA 一致，DEV自编不匹配回归通过；旧 0.8 `unverified` 状态不再代表本机现状。比较工具依旧不跑模型或自动选择胜者。

## T12 实际服务输入边界（未验证项）

- 用内存 `httpx.MockTransport` 捕获 0.8B `BaselineConfig` 经 `OpenAICompatibleRunner` 发出的请求：payload 只有 `model`、`messages`、`temperature`、`max_tokens`、`seed`、`stream`。T23 profile 的 `template_enable_thinking_false=false` **只在比较工具本地 token 长度计算中使用**，没有被 T12 runner 接收或写入请求；当前仓库也没有与该 baseline 绑定的本地推理服务模板/启动配置证据。
- 因此已验证的是**直接 Transformers 本地文本 smoke 的默认空思考块**，不是 T12 OpenAI-compatible 服务在完整基线上使用同一文本/非思考模板。将来真实 0.8 baseline 需另留服务端版本、加载类、模板及非思考设置的证据并绑定产物，不能由本 smoke 直接推断。此为后续基线验收缺口，未把未运行服务冒称缺陷复现或质量失败。

## 验证命令

```text
UV_CACHE_DIR=/tmp/recipe-distillation-t23-uv-cache uv lock --project finetuning/comparison --check --offline
Resolved 65 packages

sha256sum /tmp/recipe-distillation-t23-model/{config.json,LICENSE,tokenizer_config.json,chat_template.jinja,model.safetensors-00001-of-00001.safetensors} finetuning/configs/t23-qwen3.5-0.8b-profile.json
6 个 SHA 与 profile/原回执一致

HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-t23-venv/bin/python finetuning/comparison/smoke_qwen35_text.py --model-dir /tmp/recipe-distillation-t23-model --profile finetuning/configs/t23-qwen3.5-0.8b-profile.json --output /tmp/t23-qa-smoke-replay.json
exit 0，输出 2 token `好。`；完整短回执见 /tmp/t23-qa-smoke-replay.json

HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 COOK_DISTILL_QWEN35_DIR=/tmp/recipe-distillation-t23-model COOK_DISTILL_T23_SMOKE_REPLAY=/tmp/t23-qa-smoke-replay.json PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-t23-venv/bin/python -m pytest -q finetuning/tests/qa/test_t23_engineering.py
3 passed

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_model_comparison.py finetuning/tests/qa/test_t23_comparison.py
7 passed, 4 xfailed（旧 T23-QA-001/002）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t23_engineering.py finetuning/tests/qa/test_t23_comparison.py
All checks passed
```
