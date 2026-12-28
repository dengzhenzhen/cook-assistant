# 准备关卡集成验证

- 日期：2026-11-18；被测主分支代码：b4de871（T01/T02/T03/T04/T07均有独立QA证据）。
- 命令：`PYTHONPATH=backend:finetuning/src timeout 240 .venv/bin/python -m pytest -q backend/tests finetuning/tests`。
- 结果：exit 0；325 passed，1 warning，16.48s。警告为既有Starlette/httpx TestClient弃用，与本轮新增代码无关。
- Ruff：`/tmp/recipe-distillation-dev/finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed，exit 0。
- 用户已有未提交backend/service/__main__.py等修改保留；上述集成测试在此实际工作区执行，未覆盖这些修改。
- 范围：应用回归与微调基础工具。模型兼容性另见T02独立报告；不代表T05真实DeepSeek API、T09语义审核、T10金标准、T15 SFT或T18生产性能已验收。
