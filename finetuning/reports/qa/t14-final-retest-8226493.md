# T14 固定修复 8226493 独立终验

- 日期：2026-11-20。固定 DEV `8226493`，QA cherry-pick `98c44c1`；前置 DEV `d6750f8`、`1a1273d` 已固定。仅自编 T07 文本、内存 HTTP transport 和 ByteTokenizer 线路测试；没有真实 Gold、已审 KB、外部100查询、模型调用或网络。真实四组质量/检索收益/延迟 **NOT_RUN / BLOCKED**。
- 结论：**T14-QA-001～003 均 CLOSED，T14 离线路由/配对工具局部 PASS。** 不把 Mock 的正确性或耗时当真实模型质量。

## QA-003 与邻近边界

- `max_reference_chars=100` 小于 primary 元数据 JSON 长度时，唯一审核来源的 ID/version/role/range/raw hash 仍在模型实际 `retrieval_context`；其值与外层 `used_sources` 完全一致，完整原文仍位于 `source_text`，不复制长正文到引用。文档明确此字符预算只约束可选术语参考，primary 例外；不能把此配置误读为整个 prompt 的硬字符预算。
- 同一自编来源用真实线路的 `max_prompt_tokens=256`（ByteTokenizer 只作长度替身）触发 `prompt_over_budget`，`messages=None`、`source_text=None`、`validation_failed`，没有截断原文或把已拒来源交给模型。实际固定 tokenizer 的真实 token 长度/数据分布仍未测。
- QA-001 primary 持久化来源不丢失，QA-002 默认本地 client 不继承环境代理、不跟 302，模型名不符及 T12 usage/timeout 回归保持。模拟已审菜名和未知菜名两病例的配对 `N`、模型与检索延迟 observed/missing、provider token 缺失分母、mode/class 切片通过；未知离线不生成模型调用。固定开发路由测试的正文原文优先、同名多版本和无 Gold 入口保护也通过。

## 验证

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t14_routing.py finetuning/tests/test_rag_routing.py finetuning/tests/qa/test_t12_evaluation.py finetuning/tests/test_evaluation.py
44 passed

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t14_routing.py finetuning/tests/qa/test_t12_evaluation.py
All checks passed
```

真实 Gold0、已审 KB0、外部查询审核0；运行时的真实 prompt token、检索匹配与模型事实遵守程度都不能由这些自编测试推断。T14 整项仍等待真实配对实验。
