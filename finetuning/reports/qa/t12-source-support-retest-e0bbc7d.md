# T12 来源支持/数值固定修复 e0bbc7d 独立复测

- 日期：2026-11-20。固定 DEV `e0bbc7d`，QA cherry-pick `a92d3d0`。自编 T07 预测与外部声明格式 fixture、内存目录/文件；没有真实 Gold、模型推理、真人审核或网络请求。
- 结论：**T12-QA-006、007 CLOSED；T12-QA-005 与既有 001～004 回归通过。来源审核消费工具局部 PASS。** 真实来源支持率及 ≤1% 发布门槛 **NOT_RUN / BLOCKED**，自编声明不计真人。

## 精确复测

- **006**：份数 2 用原文“番茄”无关 span 标 `supported` 时，审核 `complete=false` 且 `assertion_review_invalid`；路径使用份数专用值/单位检查。开发固定版的 hold/连续组正负例也通过。独立 strict 断言已移除 `xfail`。
- **007**：`0.5kg == 500g`、`2.0g == 2g` 在 `_canonical_quantity` 后相等；g/kg 固定换算与数值计分开发回归通过。独立 strict 断言已移除 `xfail`。未扩大到未登记单位。
- **005**：可解析 JSON 少 `claims` 时仍保留原始食材/数字 TP；schema 仍无效、final 仍拒绝。既有 T12 001～004 与本轮 006/007 共通过。
- 来源审计：对 case/route/layer/dataset/manifest、原始字节、raw 投影、实际输入源、引用哈希的独立逐项篡改均拒绝完整率；缺记录显示 `N/A`。新增从实际 `audit_source_support.py` CLI 读带 SHA 的自编评测 JSONL 和审核 JSONL 的小型串联：完整格式输出计数，删一层签收时 `--require-complete` exit 2，改评测行文件时 SHA 错误 exit 2。工具输出 `human_identity_authenticated_by_code=false`，因此自编 `external_human` 只证实格式消费，绝非真人身份认证。

## 验证

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t12_source_support.py finetuning/tests/qa/test_t12_evaluation.py finetuning/tests/test_source_support.py finetuning/tests/test_evaluation.py
52 passed

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t12_source_support.py finetuning/tests/qa/test_t12_evaluation.py
All checks passed
```

没有真实 T10 冻结 Gold、T12/T14 推理产物和独立真人 source-support 标签。此报告仅证明工具线路，不给真实 source-supported/unsupported 比率、模型正确性、真实延迟或发布结论。
