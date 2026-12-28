# T05 预算修复与 Ruff 复测：DEV 4182300

- 日期：2026-11-18；固定修复：DEV `7e90ba9`（QA `d3f2a42`）与导入顺序修复 DEV `4182300`（QA `64c4669`）。
- 结论：T05-QA-004/005/006 继续 **CLOSED**；原预算复测遗留 Ruff I001 已 **CLOSED**。T05 工具与离线 IMPORT 局部 QA 通过。真实 DeepSeek 请求、实际费用和每菜 2～3 独立来源仍 **NOT_RUN / BLOCKED**。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t05_budget_boundaries.py finetuning/tests/qa/test_t05_collection.py finetuning/tests/test_collection.py --tb=short
→ 71 passed。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src/recipe_distillation/collection.py finetuning/tests/test_collection.py finetuning/tests/qa/test_t05_budget_boundaries.py
→ All checks passed!。
```

预算行为仍覆盖非有限/布尔/负数/非整数参数、构造后修改、Decimal 金额硬上限、Search/Fetch 单价下限、正常调用数上限、429 重试上限及先前 QA-001～003 回归。本轮未发真实 HTTP，测试用假 key 与内存 transport。
