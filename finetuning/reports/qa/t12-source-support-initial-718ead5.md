# T12 固定版来源审核入口独立 QA：718ead5

- 日期：2026-11-19。固定 DEV `718ead5`；独立树对应 `2a24f47`。使用自编预测、自编外部声明格式和本地内存文件；没有真人、真实模型或网络请求。测试模板里的 `external_human` 字段仅验证消费格式，**不能算真人审核**。真实 Gold、预测、逐字段签收均 0，实际 source-supported/unsupported 率 **NOT_RUN / BLOCKED**。
- 结论：QA-005 修复通过；来源审计绑定与缺审保护局部通过；QA-006/007 为新发现，**工具未全通过**。T12 QA-001～004 的既有严格回归在本版保持通过。

## 已通过的局部验证

- T12-QA-005：合法 JSON 中 `claims` 缺失使 `raw_schema_valid=false`，但原始已读食材/数量仍计入 raw TP/数量；final 仍拒绝。严格断言不再 `xfail`。
- 当前预测的 raw/final 断言分别列出；自编完整声明可得到相应分母，缺一条审核记录的 raw 率为 `N/A`。对 case ID、route、layer、dataset version、evaluation manifest SHA、原始响应 SHA、raw 投影 SHA、实际输入文本 SHA、来源引用 SHA 逐一篡改，完整率均拒绝。模板保持 `UNREVIEWED_TEMPLATE`，不会自动成为审核。
- 工具输出 `human_identity_authenticated_by_code=false`。测试中自称 `external_human` 的自编记录可通过**格式完整性**，不能据此称真人签收。真实身份真实性仍依赖外部流程；这部分未作为代码能证明的验收通过。

## T12-QA-006（P1，OPEN）：无关跨度可认证份数

- 复现：同一原文有“2人份”和“番茄炒蛋”。预测 raw `servings=2`；审核记录把该字段标成 `supported`，仅引原文开头“番茄”两字，`start/end/quote` 均真实有效，其余字段标 `unsupported`。运行 `test_supported_servings_requires_serving_quantity_in_the_cited_span`。
- 预期：份数 `supported` 必须在引文里出现匹配的 `2人份` 等数量语义；无关的菜名跨度应返回 `assertion_review_invalid`，真实率不可完成。
- 实际：`audit_source_support(...).complete=True`。`_evidence_supports_claim` 对未专门分支的路径使用 `str(value) in quoted or bool(spans)`，因此任意有效 span 可认证份数；类似未专门校验的 hold/连续组断言也存在同一旁路，需按字段语义核查。`--runxfail` 精确失败：`assert not True`。
- 影响：无依据新增可被错误标为 source-supported，使审计率偏低。外部审核者仍应人工判断，但入口宣称校验 span/value 的规则没有守住该最小反例。

## T12-QA-007（P2，OPEN）：等价 Decimal 数量被文本比例尺误判

- 复现：固定规则仅使用已登记 g/kg 换算。`_canonical_quantity('0.5kg') == ('500.0','g')`，`_canonical_quantity('500g') == ('500','g')`；`2.0g` 与 `2g` 同样不同。运行 `test_equivalent_decimal_quantities_match_after_unit_conversion`。
- 预期：声明的精确 Decimal 数值换算下，同单位同数值相等。
- 实际：函数返回 `str(Decimal*factor)`，尾随零被当身份差异，`_numeric_counts` 会错记数量/单位复合命中及 Gold 差异代理。`--runxfail` 精确失败 `('500.0','g') != ('500','g')`。
- 影响：等价单位/数量的指标低估；本轮未扩测其他未登记单位。

## 验证与限制

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t12_source_support.py finetuning/tests/qa/test_t12_evaluation.py finetuning/tests/test_source_support.py
33 passed, 2 xfailed（006、007）

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --runxfail finetuning/tests/qa/test_t12_source_support.py::test_supported_servings_requires_serving_quantity_in_the_cited_span finetuning/tests/qa/test_t12_evaluation.py::test_equivalent_decimal_quantities_match_after_unit_conversion
2 failed（上列预期反例）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t12_source_support.py finetuning/tests/qa/test_t12_evaluation.py
All checks passed
```

尚未运行真实 T12/T14 冻结评测目录的 CLI 全链路，因为 Gold 与实测预测不存在。自编完整声明只证明计数/绑定线路，不证明真实身份或真实 source-supported 率，也不使 ≤1% 指标达标。
