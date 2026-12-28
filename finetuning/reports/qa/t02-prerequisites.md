# T02 环境前置证据（非验收）

- 采集日期：2026-11-18；QA worktree：`/tmp/recipe-distillation-qa`，分支 `distill/qa`。
- 固定文档基线：`5364f1376e526b1ee9a03b987c483071017a7866` 的 T02 任务定义；本报告是活环境观察，不把后续 QA/T01 代码或 DEV 未完成的 T02 工作区当作被测实现。
- 状态：**前置证据已采集；T02 NOT RUN，等待 MAIN 指定 DEV 完成 commit**。下列主机是开发/QA 主机，不代表生产目标。

## 当前开发主机

| 项目 | 只读观察 | 命令 / 退出状态 |
| --- | --- | --- |
| Python | CPython 3.10.12；解释器 `/root/cook-assistant/.venv/bin/python` | `python --version`、`platform` / 0 |
| OS | Ubuntu 22.04.5 LTS，Linux `5.15.167.4-microsoft-standard-WSL2`，x86_64 | `cat /etc/os-release`、`uname -a` / 0 |
| CPU | Intel Core i5-9400F @ 2.90 GHz；6 个逻辑 CPU，6 核、每核 1 线程；WSL2 报告 | `lscpu` / 0 |
| 指令集（lscpu 报告） | SSE4.1、SSE4.2、AVX、AVX2、FMA、BMI1、BMI2；未见 AVX-512 | `lscpu` / 0；只说明当前开发环境所见能力 |
| CUDA 编译工具 | `nvcc` 12.4，V12.4.131 | `nvcc --version` / 0；不证明 PyTorch CUDA 可运行 |
| GPU，默认沙箱 | NVML 初始化失败：`GPU access blocked by the operating system` | `nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader,nounits` / 255 |
| GPU，受审升级只读查询 | NVIDIA GeForce RTX 2080 Ti；22528 MiB；驱动 595.71 | 同一 `nvidia-smi` 命令 / 0；只证明受审环境能查询硬件 |

根 `.venv` 中，`importlib.metadata.version` 查询结果：`pytest==9.1.1`、`pydantic==2.14.1`；`torch`、`transformers`、`trl`、`peft`、`accelerate`、`datasets`、`safetensors`、`sentencepiece`、`tokenizers`、`llama-cpp-python` 均为 **NOT INSTALLED**。`/root/cook-assistant/.venv/bin/python -m pip --version` 返回 `No module named pip`（退出 1）。这仅描述当前根 `.venv`，未检查或更改 DEV 的独立安装环境，也不说明系统其他环境的依赖状态。

## T02 尚需 DEV 产物与环境

- 模型 revision、tokenizer、聊天模板、非思考模式及 0.8B 对照独立配置；Transformers/TRL/PEFT 与 llama.cpp 转换/推理锁定版本或哈希：**未在本次前置检查验收**。
- 短 JSON 生成、adapter 保存/重载、GGUF 转换、CPU 生成及完整命令/退出状态：**NOT RUN**。根 `.venv` 缺训练栈，默认沙箱 GPU 查询受 OS 阻断；无模型下载或训练尝试。
- API 模型名、Search/Fetch 能力与报价的当期核实：**NOT RUN**；没有付费调用或凭证读取。
- 目标生产 CPU、RAM、线程数、并发、延迟/内存上限、自动通过与回退目标：**未指定，性能发布验收 BLOCKED**。上述 i5-9400F 和 RTX 2080 Ti 不能充当生产目标预算或模型性能实测。

本报告仅供 DEV 的 T02 环境锁与后续 QA 验收引用；待 MAIN 指定完成的 DEV commit 后，QA 再按 `environment-lock.md` 逐项验证并独立记录结果。
