# T02 独立复测：ea5758b

- 日期：2026-11-18；DEV CPU 修复 `eca77cd` 精确 cherry-pick 为 QA `ea5758b`。其前置 T07 修复 `c79db34` 精确 cherry-pick 为 `b1e2734`，T07 另案报告。
- 初验缺陷：`T02-QA-002`，见 `t02-3dc195a.md`；初验失败证据提交 `76b1587`。
- 结论：**T02 环境与本机兼容性冒烟通过独立 QA 验收**。目标生产 CPU 与性能门槛仍未确定，故不代表可发布性能达标。

## 修复复测

- 同一只读外部 `llama-server`、F16 GGUF 和非思考 prompt，标准 `smoke_cpu_server.py` CLI 连续运行两次，均 exit 0，HTTP 200，`content` 精确为 `{"ok": true}`，解析对象一致，23 evaluated / 6 predicted tokens。
- 两次启动都实际遇到 2 个加载期 HTTP 503；脚本在 `/health` 有界等待后各发一次 `/completion`，输出的 `health_loading_503_responses=2`。每次结束后无遗留 `llama-server` 进程。
- QA 自有 mock 回归验证 503→健康→completion 的 GET/GET/POST 顺序及超时清理；DEV 测试另验证 401 等非加载错误立即失败。T02-QA-002 已关闭。

## 完整 T02 证据链

- 清单所列本地权重、config、tokenizer 配置、chat template、llama.cpp checkout 和 F16 GGUF 的哈希/版本均由 QA 独立核对。权重 SHA256 `f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b`，模板 `a55ee1b1660128b7098723e0abcd92caa0788061051c62d51cbe87d9cf1974d8`，GGUF `fa63a602bb48def48fb6bcf238d4065074dec0055bee63ab913701db66035ebc`；llama.cpp revision `ad9d9e8f50e6ff9a6bfbbdd3aef6d74a8428cf4e`。
- QA 以固定本地 0.6B 权重、`--model-dir --local-files-only` 和现有锁定 DEV `.venv` 解释器，独立跑 CUDA base 与保存后重新加载的未训练 LoRA adapter，均实际生成 `{"ok": true}`。QA adapter safetensors SHA256 与 DEV 证据一致，为 `6eac4ebfc9727dca4202099db11b7fcbf355f6d2688e7e42baf859bcc68147d6`。
- QA 将相同模型重新转换到自身 ignored 目录，F16 GGUF 哈希与 DEV 固定夹具逐字节一致；并以该固定 GGUF 做 CPU server 内容生成。GPU 与 CPU 使用同一 prompt，其 SHA256 均为 `e79169ff11094aa25caf87ea17ae92ca6c1245bf2f8f2bc17de47f9a3661d0dd`。
- `uv lock --check --offline` 解析 93 包；只读 `uv pip check` 检查现有 80 个已安装包兼容，sentencepiece 实际版本为 0.2.1，依赖清单含 OR-Tools；环境清单固定 CMake 工具版本 3.31.10。未在 QA 环境安装或下载。官方 DeepSeek 公开定价、`deepseek-flash` 名称及 Search/Fetch 端点在初验报告中独立核对；无付费调用。
- 复核本 worktree 保留的两次标准 CLI 原始 summary、完整 response 和 server 日志：文件时间分别为本地 08:11:00 与 08:11:10；response 的模型路径均为固定外部 GGUF，prompt 与 GPU 产物逐字一致。两次 summary 均记录 `health_loading_503_responses=2` 与 `status=PASS`。同日重新计算固定外部 GGUF 与 QA 独立转换 GGUF 的 SHA256 相同，并确认 llama.cpp checkout 和 sentencepiece 实际版本；本次续验未重复启动模型。

## 验证命令与结果

```text
python3 finetuning/scripts/smoke_cpu_server.py --server /tmp/recipe-distillation-dev/finetuning/cache/llama.cpp/build-cpu/bin/llama-server --model /tmp/recipe-distillation-dev/finetuning/artifacts/t02-smoke/qwen3-0.6b-f16.gguf --prompt finetuning/artifacts/t02-qa-gpu/prompt.txt --output finetuning/artifacts/t02-qa-cpu-retest-1 --timeout 180
→ PASS；HTTP 200；content={"ok": true}；health 503=2。

同一命令仅将 --output 改为 finetuning/artifacts/t02-qa-cpu-retest-2
→ PASS；HTTP 200；content={"ok": true}；health 503=2。

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests --tb=no
→ 223 passed in 4.80s（包含 T07 独立回归，T07 另案结论）。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests
→ All checks passed!。
```

本验收限于固定版本的加载、未训练 adapter 重载、F16 转换及开发主机本地 CPU 内容兼容性。不声称 T15 训练、菜谱抽取质量、T17 量化精度、T18 目标 CPU 延迟或生产发布门槛已完成；T01 目标 CPU/性能预算仍为阻塞项。
