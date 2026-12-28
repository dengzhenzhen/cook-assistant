# T08 v5 时长提示词独立 QA

固定 DEV 提交 `1db9b302745a98d1c23e4e07ecc5e32a5cd7c04e`，QA 工作树取为 `25df42a`。结论：**PASS（离线提示词、schema 版本与重放契约）**，本轮无新缺陷。没有接触或重启正在运行的原 Ollama 批次。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --tb=short finetuning/tests/qa/test_t08_line_ollama.py finetuning/tests/qa/test_t19_line_reconcile_qa.py finetuning/tests/test_teacher.py finetuning/tests/test_cost_ledger.py finetuning/tests/test_gold_review.py` → **169 passed，0 failed，0 xfail**。Ruff 0.14.5 检查本次相关生产模块、DEV 与 QA 测试 → **All checks passed**。

独立 QA 核对 `t08-1.6-line-duration-guide` 的请求继续发送 v4 原生裸 JSON schema，`teacher_line_evidence.py` 的 schema 定义在此提交中未改动；新系统/用户提示词清楚区分无来源时间的 `missing` 与来源明确模糊时间的 `unknown`，并强调范围不能冒充精确端点及近似食材用量不能标为精确。v4 layered 提示词 SHA-256 保持 `5983cb776c10b9a87934bfc4732e0293df6fb864a07dd827e0fc269cc05b2577`，1.2/1.3/1.4 固定哈希亦保持；v5 使用新哈希。

自编离线 HTTP 回复在 1.2—1.6 版本经 T10 重放；v5 T19 本地教师基线可计一个候选，来源、规范化标签、提示词、原始回复/哈希、证据、原因和用量的篡改均使候选降为零，尝试记录与本地资源成本未知标记保持。缺来源时长被标为 `missing` 而非 `unknown`、不虚构可调度 Recipe 的开发回归也通过。

## 边界

本轮只验证版本化提示词及离线解析/重放控制流，不证明 Ollama 在真实批次中能稳定遵循指令，也不证明人工语义质量或真实费用。所有请求由 `httpx.MockTransport` 承接，未调用付费服务或本地模型。
