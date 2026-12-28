# T12 固定实现独立初验：DEV e56eafe

- 日期：2026-11-19；固定 DEV `e56eafe`，QA cherry-pick `68e8fe8`。只用自编 Gold 形状、内存 `httpx.MockTransport` 和缺 Gold 的本地 CLI；未访问真实模型服务/API。
- 结论：**工具局部 FAIL**。T12-QA-001/002 属指标口径缺陷，T12-QA-003 属 token 记录完整性缺口。真人 Gold 0、真实 A/B 基线 0，T12 整项仍 **BLOCKED**。

## 可复现问题

| ID / 严重性 | 任务、复现、预期与实际 |
| --- | --- |
| T12-QA-001 / P1 | `evaluation._layer_counts()` / `METRICS.md` 关键依赖漏边。自编 Gold 有 `prep-1(搅拌) -> cook(加热)` 关键边，原始预测只给 `prep-2(搅拌) -> cook`。两个不同操作被 `_edges()` 归一化为同一个 `(搅拌,加热)`，实际 `critical_missed_edges=0/1`；预期 `1/1`。重复操作名在烹饪中合法，不能用名称合并关键边。独立严格 xfail。 |
| T12-QA-002 / P1 | `evaluate_one()` 与 `_layer_counts()` / T12 原始与最终分层。direct 原始 JSON 满足 T07 Schema，食材与显式 `2个` 正确，仅一条 evidence quote 与 source 不符，因后续 T07 转换失败。实际 `raw_parseable=true`、`raw_schema_valid=true`，但 `raw_recipe=None`，原始实体 TP 变为 0、两食材全部 FN、数量 0；最终失败正确。预期转换前原始字段仍按可提取内容单独计 TP/数值，证据错误另记，不能把原始局部正确项等同最终不可用。独立严格 xfail。 |
| T12-QA-003 / P2 | T12 任务要求逐样本保存输入/输出 token。成功的本地 OpenAI 形状响应若缺 `usage`，`evaluate_one()` 保留 `usage=None`，仍允许成功并且整体报告没有缺 token 数量/错误类别；`run_baseline()` 写 manifest 前不检查完整性。预期至少显式汇总并标出缺 usage 的成功样本，不能把 token 采集完整性当已验。独立严格 xfail；实际服务是否返回完整 usage 未运行。 |

## 已通过的局部范围

- `N/E/A/F` 固定计数、空分母 `N/A`、合格请求全拒答时 `A/N=A/E=0` 且食材累计 FN；坏原始 JSON、timeout 仍留在 `N`，最终错误信封与原始字节分开。
- `1千克/1000克` 的 DEV 自编等价测试，以及 QA 对数量正确/单位不等价/时长正确的三分量微计数；拒答时显式值不拿到分。原始和最终层分别输出。
- 同一请求 hash 但不同来源的两个 Gold 形成两个不同 case ID，direct/layered 成对保留；mode、观察到的 input class 切片及 Wilson 95% 区间产生。观察不到的类别目前没有显式零样本缺口清单，真实类别覆盖仍未验证。
- `unsupported_assertions_proxy` 清楚标为 **Gold 断言差异代理**，并置 `source_support_manual_review_required=true`；真实逐字段 source-support 人工审计指标及 accepted correctness **NOT_RUN/未实现**，不能以代理值证明“无依据新增≤1%”。
- 本地 loopback MockTransport 核 seed/model/原始响应/合法 usage 白名单及超时无 usage；配置拒绝远端。实际 CLI 在 Gold manifest 缺失时 exit 2、未建输出目录；`run_baseline()` 入口先读 Gold 才能发 HTTP。真实服务响应模型、token、延迟和能力仍未运行。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t12_evaluation.py finetuning/tests/test_evaluation.py --tb=short
→ 17 passed, 3 xfailed in 2.30s（QA-001～003 各 1）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t12_evaluation.py finetuning/src/recipe_distillation/evaluation.py finetuning/tests/test_evaluation.py finetuning/scripts/evaluate_baseline.py
→ All checks passed!
```

Gold 未冻结、真实基线未执行，所有自编数值只证明计算分支。未来发布仍需冻结匹配/容差/严重度规则、真实类别最小量、逐样本原始输出与 token/耗时、人工关键边签收；本报告不宣称质量达标。
