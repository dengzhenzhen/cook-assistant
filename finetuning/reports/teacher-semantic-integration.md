# 教师与语义工具组件集成验证

- 被测主分支：`a505ac0`。T08/T09 工具通过独立 QA `9e6c3b5`；整任务真实实验仍 BLOCKED。
- 完整回归：`PYTHONPATH=backend:finetuning/src timeout 240 .venv/bin/python -m pytest -q backend/tests finetuning/tests --junitxml=finetuning/artifacts/qa-main-a505ac0.xml` → exit 0，492 passed，32.87s，1 条既有 Starlette/httpx 弃用警告。
- 静态检查：`/tmp/recipe-distillation-dev/finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。
- 覆盖教师响应、用量缺失拒绝、推理文本不入库、校准证明绑定、语义证据/来源绑定、隔离版本和既有后端回归。Mock 仅验证工具行为。
- 真实教师 100 配对、真人校准、真实误拒率、Gold、SFT 未运行，未据此报告模型质量或发布通过。
- 新增公开候选池为 351 篇（包含原 60 篇），单仓库来源，QA 溯源审计见 `qa/t05-public-pool-351-audit.md`；不代表真人审核或训练资格。
- 检查时用户既有后端、编辑器和忽略文件修改仍保留；本结果反映该工作区状态。
