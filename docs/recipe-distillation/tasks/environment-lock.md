# T02：模型与实验环境锁定

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：已验收（T02约定范围；不等于真实SFT/模型质量/生产性能验收）。
- 范围：首版。
- 前置任务：[T01](./scope-contract.md)。
- 负责人：DEV；开始日期：2026-11-18；环境清单版本：1.0。

## 任务描述

建立可复现的训练、教师推理和 CPU 推理环境，确认所选模型真实可加载。

## 实现方案细节

1. 锁定 Qwen3-0.6B revision、tokenizer、聊天模板和非思考模式；0.8B 对照组使用独立配置。
2. 分别锁定 Transformers/TRL/PEFT、llama.cpp 转换和推理版本；记录 Python、CUDA、驱动、GPU 与 CPU 指令集。
3. 建立小型兼容性冒烟流程：加载模型、生成短 JSON、保存并重新加载 adapter、转换测试模型并在 CPU 生成。
4. 核实实际 API 模型名称、Search/Fetch 能力及报价，记录查询日期；凭证只从环境读取，不进入日志或产物。

## 交付物

- 环境清单与依赖锁。
- 兼容性冒烟报告。

## 验收准则

- [x] DEV 自检：锁定环境、GPU 基础模型及 adapter 重载、CPU GGUF 均输出短 JSON，命令和退出状态见阶段报告；QA 待复测。
- [x] DEV 自检：模型、模板、权重和转换工具有版本或哈希；F16 GGUF 导出兼容性通过，仍不能据此启动未经 T11/T12 准备的大规模训练。
- [x] 提供不含凭证的环境清单及依赖锁定文件。
- [x] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；QA 尚未验收。
- 配置及数据版本：[环境清单](../../../finetuning/environment.json) 1.0、[依赖配置](../../../finetuning/pyproject.toml)、[uv 锁](../../../finetuning/uv.lock)；固定 Qwen3-0.6B revision `c1899de289a04d12100db370d81485cdf75e47ca`、llama.cpp commit `ad9d9e8f50e6ff9a6bfbbdd3aef6d74a8428cf4e`；无训练数据。
- 验证命令与结果：`UV_CACHE_DIR=finetuning/cache/uv uv sync --project finetuning --locked --offline` → exit 0、93 resolved/80 audited；`UV_CACHE_DIR=finetuning/cache/uv uv lock --project finetuning --check --offline` → exit 0；`HF_HOME=finetuning/cache/hf finetuning/.venv/bin/python finetuning/scripts/smoke_model.py --model-dir finetuning/models/qwen3-0.6b --local-files-only --output finetuning/artifacts/t02-dev-rerun` → exit 0，GPU 原模型与重载 adapter 均 `{"ok": true}`；`python3 finetuning/scripts/smoke_cpu_server.py --prompt finetuning/artifacts/t02-dev-rerun/prompt.txt --output finetuning/artifacts/t02-dev-rerun` → exit 0，CPU HTTP 200、`content={"ok": true}`；F16 GGUF 转换 exit 0；就绪竞态修复的 `PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_t02_cpu_smoke.py` → 2 passed（真实 GGUF 复测待 QA）。完整构建/转换命令、哈希和中间失败见[兼容性报告](../../../finetuning/reports/t02.md)。
- 产物链接：[环境清单](../../../finetuning/environment.json)、[依赖锁](../../../finetuning/uv.lock)、[GPU/adapter 冒烟脚本](../../../finetuning/scripts/smoke_model.py)、[CPU server 冒烟脚本](../../../finetuning/scripts/smoke_cpu_server.py)、[兼容性报告](../../../finetuning/reports/t02.md)、[可审阅小证据](../../../finetuning/reports/t02-compatibility.json)。
- 已知限制与后续动作：QA 发现首版锁缺 OR-Tools（T02-QA-001），现已补；converter 首跑缺 sentencepiece、CLI 首跑错误模板包装也已记录并修复。QA 运行已提交 CPU 入口时又发现模型加载期 HTTP 503 导致退出（T02-QA-002）；入口已改为等待 `/health` 就绪，仅对加载期 503 重试，mock 回归 2 passed，但修订入口仍待独立真实复测。当前 LoRA 是未训练的兼容性 adapter；F16 GGUF CPU 短 JSON 不证明训练、量化精度或生产 CPU 延迟。目标 CPU 信息仍为 T01 性能发布阻塞项。

## 历史工具QA局部验收记录

- 工具开发版本：`85c5f07`、`313398d`；QA复测提交：`3427d64`。
- 工具/配置/依赖锁局部通过：79 passed，离线锁校验92包通过；T02-QA-001关闭。见[报告](../../../finetuning/reports/qa/t02-retest-313398d.md)。
- 集成版本：`3e7b097`。真实独立环境安装、模型生成、adapter和GGUF CPU仍为NOT_RUN；T02整项未验收，不能启动规模化训练。

## MAIN最终验收记录

- 开发版本：`eca77cd`；独立QA提交：`0f3c6c3`；集成检查点：`b4de871`。
- 独立QA报告：[t02-retest-ea5758b.md](../../../finetuning/reports/qa/t02-retest-ea5758b.md)。
- 集成后验证：后端与finetuning全量回归325 passed，Ruff通过。历史失败和修复报告保留，以本节为当前验收状态。
- 实测范围：固定0.6B CUDA JSON、未训练adapter重载生成、QA独立F16转换哈希一致、两次标准CPU服务各经历2次加载503后返回合法JSON且进程清理；T02-QA-002关闭。仍不代表T15训练、T17量化精度或T18目标机性能达标。
