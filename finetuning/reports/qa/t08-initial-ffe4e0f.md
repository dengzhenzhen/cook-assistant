# T08 独立 QA 初验：DEV ffe4e0f

- 日期：2026-11-18；任务：T08 教师标注；固定 DEV commit `ffe4e0f`，QA cherry-pick `6e042e8`，基于 T05 修复 QA `d3f2a42`。
- 结论：**工具 Mock 局部验收 FAIL（T08-QA-001/002）；T08 整项 BLOCKED**。真实 100 条同原文配对、逐字段人工误差统计、教师选型、T06 100 对真人校准均 **NOT_RUN**。无真实 DeepSeek、本地 27B、外网、真 key 或付费调用。

## 缺陷

| ID / 严重性 | 复现与实际 | 预期 |
| --- | --- | --- |
| T08-QA-001 / P2 | 本地 `httpx.MockTransport` 响应的 `usage` 包含合法 `prompt_tokens`、`completion_tokens`，再附 `reasoning_content: "private chain of thought"`。流水线成功生成 candidate，`teacher_attempts.usage_json` 原样保存额外的思考文本。`TeacherClient` 只校验两个 token 字段，却归档整份 usage 对象。 | 只归档必要且已校验的用量数值；响应任意位置的思考文本不能进入审计或训练数据。 |
| T08-QA-002 / P1 | 自写 JSON 只填 `human_reviewed_pairs: 100`、`threshold_human_calibrated: true`、`reviewer_ids: ["claimed-reviewer"]`，没有逐对审核记录、T06 复核文件或可验证来源，仍能构造 live `TeacherPipeline`。测试用本地 `BaseTransport`，只检查构造，未发 HTTP。 | 未有可核对的 100 对真人判断与阈值校准时，不应解锁真实教师运行；至少关联并验证相应 T06 审核产物。 |

## 通过的局部边界

- 自编 T07 direct/layered 两路线均生成原文哈希、clean 哈希、模型声明修订版、实际响应模型 tag、提示词版本/哈希、采样参数、usage、证据和转换结果；候选为 `SIMULATED`、`training_eligible=false`、`pending_t09_t10_review`，未自动创建 reviewed 阶段。
- 请求传入精确原文与 clean 文本，并标记为不可信资料；DeepSeek 模式关闭 thinking，JSON 格式请求设置正确。常规 `message.reasoning_content` 不归档；`<think>` 正文被拒绝且 answer_content 为空。失败原答案、有限 repair、无效证据和 HTTP timeout 回归由 DEV 测试覆盖。
- 同一版本成功标签命中缓存；模型修订版变化产生独立任务和候选；一次 timeout 失败后重跑可成功，先前失败审计行保留。
- live 教师与模拟预算模式不匹配、DeepSeek 低报峰值调用价均在 HTTP 前拒绝；local URL 的非 loopback、HTTPS、userinfo、query、非 `/v1` 路径均拒绝。预算金额精度继承已复测的 T05 `CallBudget` 修复。

## 命令与结果

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t08_teacher.py finetuning/tests/test_teacher.py --tb=short
→ 34 passed, 2 xfailed in 1.98s

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t08_teacher.py
→ All checks passed!

同一 Ruff 0.14.5 检查 teacher.py、teacher_candidate.py、test_teacher.py、QA test
→ FAIL: teacher.py:3:1 I001, test_teacher.py:1:1 I001（导入顺序）。
```

2 个 `xfail(strict=True)` 为已确认缺陷的验收断言，修复后须撤除标记并重跑。T05 `collection.py` 的 I001 已在 T05 复测报告中列明。本报告只覆盖工具可模拟行为；真实教师输出质量、实际费用、校准真实性及训练资格未获证据，不能据此通过整项 T08。
