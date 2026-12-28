# T08 行证据 v3 独立 QA

固定 DEV 提交 `e63c7381a88e23e46737832ec3bb5d6b3f788628`，在已含 T19 前置 `f6d0516`、`305b312` 的 QA 工作树中取为 `c21d82e`。范围为 v3 `t08-1.4-line-evidence` 的离线工具契约；真实 Ollama 由 MAIN 另行验证。

## 结果

**PASS：离线工具契约。** 无本轮产品缺陷。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --tb=short finetuning/tests/qa/test_t08_line_ollama.py finetuning/tests/qa/test_t19_line_reconcile_qa.py finetuning/tests/test_teacher.py finetuning/tests/test_cost_ledger.py finetuning/tests/test_gold_review.py` → **125 passed，0 failed，0 xfail**。

Ruff 0.14.5 检查本次改动的四个生产模块、两个 DEV 测试及两个 QA 测试 → **All checks passed**。

独立 QA 覆盖：

- v3 JSON schema 将 direct claim 的 `evidence` 和 layered 的 `servings_evidence`、`quantity_evidence`、`duration_evidence` 列为必需数组；v2 结构及 1.2/1.3 的提示词重放仍保持。
- direct 明确声明、layered 明确用量和时长在证据缺失、空数组或错误类型时失败；v3 流水线保存原始 HTTP 回复及 SHA-256，标签阶段失败且不生成候选。
- 自编 HTTP 夹具对 1.2、1.3、1.4 的原始回复与规范化结果执行 T10 重放，核对模型格式和无凭证请求。T19 v3 对账基线产生一个本地候选；来源、规范化标签、协议、提示词、答案/哈希、证据数组和用量篡改均降为零候选，尝试及未知本地费用保留。

## 边界

测试只使用自编样例和 `httpx.MockTransport`；QA 没有运行真实 Ollama 或付费 API。v3 schema 和程序检查能要求证据数组及可重放的原文引用，但不能把未经人工复核的模型语义或真实费用判为通过。实际模型是否稳定生成满足 v3 的候选仍待 MAIN 实测。
