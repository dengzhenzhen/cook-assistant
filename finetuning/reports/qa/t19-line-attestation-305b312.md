# T19 行证据候选对账独立 QA

固定 DEV 提交：`f6d0516`（Ollama 本地教师费用分类）及其后继 `305b312`（原始回复和来源重放绑定）。QA 工作树中分别取为 `da3f209`、`77b7d95`；后一提交先取入，随后补齐前置提交。中间状态出现的 `unknown teacher provider` 是缺少前置提交所致，补齐后不再复现，**不登记产品缺陷**。

## 结果

**PASS（T19 固定提交范围的离线工具验收）**。运行：

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --tb=short finetuning/tests/qa/test_t19_line_reconcile_qa.py finetuning/tests/test_cost_ledger.py finetuning/tests/qa/test_t19_cost_ledger_qa.py`

结果：**37 passed，0 failed，0 xfail**。`/root/cook-assistant/finetuning/.venv/bin/ruff check finetuning/tests/qa/test_t19_line_reconcile_qa.py`：**All checks passed**。

独立 QA 离线夹具通过 `httpx.MockTransport` 产生自编原始行号回复、规范化输出和 SQLite 尝试，随后把已模拟的尝试标成 LIVE，只用于测试账本分支，不构成真实 LIVE 供应商证据。基线计入一个本地候选、一个本地资源费用未知尝试，API 发票现金及总单位成本没有被伪造。分别篡改来源原文、规范化引用、协议标记、候选提示词版本、原始答案但保留旧哈希、答案及其哈希、尝试提示词哈希、尝试 token 用量后，候选均降为零并标记为 `answer_unconverted`；尝试数量及本地资源费用未知计数仍保留，候选单价分母不再生成。

## 边界

此次没有请求付费 API、真实 Ollama 或安装模型。手工将模拟尝试标为 LIVE 只验证完整版本的对账逻辑，不证明真实调用、供应商发票、签名防篡改、人工审核、训练或部署成本。T08 真实模型回复仍由 MAIN 单独验证；T19 的实际单位费用与扩规模结论仍需真实候选、发票和资源测量。
