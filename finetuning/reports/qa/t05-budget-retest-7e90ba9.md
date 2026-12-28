# T05 预算边界独立复测：DEV 7e90ba9

- 日期：2026-11-18；任务：T05；被测 DEV commit `7e90ba9`，QA 工作树 cherry-pick `d3f2a42`，基底 QA `6f4670e`。
- 结论：**T05-QA-004、005、006 已关闭**。局部预算控制验收通过；T05 真实 DeepSeek Search/Fetch、实际费用与每菜 2～3 独立来源仍 **NOT_RUN / BLOCKED**。本轮所有 HTTP 只通过本地内存 transport，使用假 key。

| 缺陷 | 固定版复测证据 |
| --- | --- |
| T05-QA-004 / P1：NaN/Infinity 绕过有限预算 | `max_calls`/`max_cost_usd` 的 NaN、Infinity 在构造时抛 `ValueError`；负数/负无穷及非整数调用数也拒绝。CLI 对 `--max-cost-usd nan/inf/-inf` 在读取 key、建库前退出。构造后把调用数、金额、单价、授权或模式变成非法值，`reserve()` 再验证并且 `calls` 保持 0。 |
| T05-QA-005 / P2：金额容差超支 | 声明金额 `REQUEST_PRICE_USD - 5e-13` 时，`DeepSeekClient.request()` 在 HTTP 前返回 `budget_exhausted`；内存 transport 收到 0 次请求。精确单次金额正常放行 1 次，第二次被拒绝。金额比较使用 Decimal，无原有 `+1e-12` 容差。 |
| T05-QA-006 / P3：布尔配置 | `max_calls=True` 和 `max_cost_usd=True` 在构造时被拒绝；构造后突变为布尔值在下一次 reserve 被拒绝。 |

补充验证：共享可配置单价低于 `REQUEST_PRICE_USD` 时，live Search 与 Fetch 均在请求前拒绝，预算调用数为 0；有限调用数和金额的普通路径严格在第二次请求前停止；已有 429 重试只保留 1 次预留的 QA 用例、T05-QA-001/002 缓存和模式边界、T05-QA-003 环境 key 边界一并通过。离线 `httpx.BaseTransport` 用于覆盖 live 分支，只证明库层调用边界，不作为付费集成证据。

## 命令与结果

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t05_budget_boundaries.py finetuning/tests/qa/test_t05_collection.py finetuning/tests/test_collection.py --tb=short
→ 71 passed in 7.29s（原 9 个 xfail 已改为正常通过，新增非整数、突变、低报价格用例）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t05_budget_boundaries.py
→ All checks passed!

同一 Ruff 命令加 finetuning/src/recipe_distillation/collection.py finetuning/tests/test_collection.py
→ FAIL: collection.py:3:1 I001 import block is un-sorted or un-formatted
```

Ruff I001 是 DEV 修复提交的新导入顺序问题；不影响上述预算行为结论，但生产文件 lint gate 尚未通过。QA 未修改生产代码，已通知 MAIN。修复后应重跑相关 Ruff。未开展 361 项全回归或真实网络调用。
