# T08 思考归档修复独立复测：DEV 057a26f

- 日期：2026-11-18；固定版：T08 DEV `ffe4e0f`（QA `6e042e8`）加 DEV `057a26f`（QA `5b18d7f`）。
- 结论：**T08-QA-001/P2 CLOSED**。T08-QA-002/P1 校准凭证缺陷仍 **OPEN**；工具 Mock 局部 QA 尚未全部通过。真实 100 条分层原文配对、人工逐字段质量统计、教师选型和真实费用仍 **NOT_RUN / BLOCKED**。

## QA-001 复测范围

- Mock 服务把 `reasoning_content` 字符串作为额外 `usage` 字段返回，流水线仍生成候选，但 SQLite `teacher_attempts.usage_json` 仅保留 `prompt_tokens` 和 `completion_tokens` 两个已校验整数；全 SQLite dump 不含私有思考文本。候选标签保留正确用量数值。
- Mock 服务把 `reasoning_content` 键和私有文本放入答案 JSON，响应被标记 `thinking_content`，`answer_content` 为 NULL、label 阶段失败；全 SQLite dump 不含该私有文本。既有 `<think>` 正文也保持拒绝。
- T07 direct/layered、原文/clean 溯源、模型实际 tag/声明修订版、提示词和采样信息、版本缓存、失败后恢复、live/模拟模式、DeepSeek 峰值单价和本地 loopback 边界均继续通过。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t05_budget_boundaries.py finetuning/tests/qa/test_t05_collection.py finetuning/tests/test_collection.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/test_teacher.py --tb=short
→ 109 passed, 1 xfailed in 9.09s（唯一 xfail 是 T08-QA-002）。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src/recipe_distillation/collection.py finetuning/src/recipe_distillation/teacher.py finetuning/scripts/teacher_candidate.py finetuning/tests/test_collection.py finetuning/tests/test_teacher.py finetuning/tests/qa/test_t05_budget_boundaries.py finetuning/tests/qa/test_t08_teacher.py
→ All checks passed!。
```

全部响应来自内存 `httpx` transport，测试用假 key，没有真实 API、27B 权重下载或模拟标签训练资格。QA-002 修复前不能把自报计数 manifest 当作已完成的 T06 真人校准。
