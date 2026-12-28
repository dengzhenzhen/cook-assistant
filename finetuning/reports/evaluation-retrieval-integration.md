# 评测与检索组件集成验证

- 被测主分支：`b61b2bf`；T12 DEV `bbc8711` / QA `2c114e3`，T13 DEV `1e8252d` / QA `7c9ec78`。
- 后端：`PYTHONPATH=backend timeout 240 .venv/bin/python -m pytest -q backend/tests --junitxml=finetuning/artifacts/qa-backend-b61b2bf.xml` → exit 0，102 passed，19.85s，1条既有Starlette/httpx弃用警告。
- 微调：`COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src timeout 240 /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests --junitxml=finetuning/artifacts/qa-finetuning-b61b2bf.xml` → exit 0，502 passed，47.99s，无skip/xfail。
- 合计 **604 passed**；`ruff check finetuning/src finetuning/scripts finetuning/tests` 全范围通过。
- T12-QA-001～004及T13-QA-001～003在上述固定版本严格复测通过。普通菜名base不再接收Gold原文，评分真值保持；检索查询标注门槛、报告哈希和中文词边界均有回归。
- 本轮只验收已有自动指标和检索工具。后续独立QA新发现T12-QA-005：整体Schema无效时，仍可读的原始字段得分未保留，修复待验；原计划实际source-supported新增率还需人工来源审计输入与计分工具。现有Gold差异proxy诚实标记为诊断，不能代替该指标。604通过不证明这些尚未覆盖的要求已完成。
- 真实Gold、已审核KB、100条外部检索查询、A/B模型基线与source-support人工实测均为0/NOT_RUN；未运行训练或发布。用户既有修改保留。
