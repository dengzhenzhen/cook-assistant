# T08 v4 状态、值、证据、原因耦合独立 QA

固定 DEV 提交 `2d0cf564943c900ab6242a017bace00cdcccabe7`，QA 工作树取为 `e8c01f4`。前置 T08 v3 与 T19 `f6d0516`、`305b312` 均已取入。结果为 **PASS（离线工具契约）**；本轮无产品缺陷。

## 验证

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --tb=short finetuning/tests/qa/test_t08_line_ollama.py finetuning/tests/qa/test_t19_line_reconcile_qa.py finetuning/tests/test_teacher.py finetuning/tests/test_cost_ledger.py finetuning/tests/test_gold_review.py` → **154 passed，0 failed，0 xfail**。Ruff 0.14.5 检查本次相关四个生产模块、两个 DEV 测试和两个 QA 测试 → **All checks passed**。

独立 QA 核对 v4 `t08-1.5-line-coupled` 的 JSON schema 必须列出人数、食材用量/单位、时长、对应状态、证据及估计原因；可缺的值在结构上可为 `null`，但明确状态不能以 `null` 冒充有值。layered 人数、单位、时长与原因字段缺失，明确字段置 `null`，估计无原因，明确值却带估计原因，缺失状态却带证据，未知状态无证据，均拒绝。direct 声明缺原因键、明确状态带原因或估计状态无原因亦拒绝。

自编 `httpx.MockTransport` 检查 1.2、1.3、1.4、1.5 的原始回复、规范化标签和 T10 LIVE 分支重放；旧三版提示词哈希保持既有固定值，v4 使用独立哈希和原生裸 JSON schema。T19 v4 基线只计一个本地候选；来源、标签、原始回复、证据、原因、提示词及用量篡改后候选降为零，同时保留本地尝试及未知资源成本，不制造 API 发票金额或单位成本。

## 边界

本轮没有真实 Ollama、付费 API 或模型训练调用；LIVE 重放测试将自编模拟行临时标为 LIVE，仅验证离线核对算法。模型是否稳定产生满足 v4 的回复、人工语义审核及真实费用由 MAIN 和后续任务验证。
