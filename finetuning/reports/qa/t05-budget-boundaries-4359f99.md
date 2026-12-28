# T05 独立 QA：预算数值边界（固定版 4359f99）

- 日期：2026-11-18；任务：T05 搜索与完整正文采集；被测 commit：`4359f99`（含 DEV `b9c0c2c`、`df5c58f`）。
- 结论：**FAIL，新增 T05-QA-004/005/006**。其中 QA-004 可使金额或调用数失去有限上限，阻止 T05 费用控制验收。仅测试本地内存 HTTP 传输；真实 DeepSeek 请求、实际费用和多来源仍 **NOT_RUN / BLOCKED**。

## 缺陷

| ID / 严重性 | 复现和实际结果 | 预期结果 |
| --- | --- | --- |
| T05-QA-004 / P1 | `CallBudget(max_calls=3, max_cost_usd=float('nan' 或 'inf'), allow_paid=True)`，或 `max_calls=float('nan' 或 'inf'), max_cost_usd=1` 均构造成功。`DeepSeekClient` 配本地 `httpx.BaseTransport` 后，各发出并预留 3 次 Search 请求；未见有限金额或调用数上限。CLI `--max-cost-usd nan/inf` 也越过预算配置检查，直到缺环境 key 才停止。原因是 `< 0`、`<= 0` 及 `>` 对 NaN 为假，Infinity 亦通过正数检查。 | 非有限调用数和金额在配置入口拒绝，任何 HTTP 前失败。 |
| T05-QA-005 / P2 | `max_cost_usd=REQUEST_PRICE_USD - 5e-13`，仅给 1 次调用预算，本地传输仍发出 1 次 Search。`reserve()` 的 `+ 1e-12` 容差使估算预留金额超过声明的硬上限。 | 金额低于单次最坏估算价格时不得预留或发请求。 |
| T05-QA-006 / P3 | 布尔 `max_calls=True` 或 `max_cost_usd=True` 通过库层构造；Python 将布尔作为数值参与比较。此配置仍有界，但类型与预算单位含义不明确。 | 拒绝布尔预算参数；调用数应为非布尔整数，金额为有限数。 |

负数和负无穷配置被正确拒绝。正常 `max_calls=1, max_cost_usd=REQUEST_PRICE_USD` 在首个请求后，第二次请求前返回 `budget_exhausted`，本地传输共见 1 次 HTTP。CLI `--max-cost-usd=-inf` 在读取 key 前被拒绝。HTTP 路径均为本地自定义传输，测试仅使用假 key，未触网或读取真实凭证。

## 验证日志

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t05_budget_boundaries.py finetuning/tests/qa/test_t05_collection.py finetuning/tests/test_collection.py --tb=short
→ 34 passed, 9 xfailed in 7.31s

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t05_budget_boundaries.py
→ All checks passed!

本地 BaseTransport 对四种 nonfinite 配置逐项调用 3 次 request：
cost_nan: local_http=3, reserved=3
cost_inf: local_http=3, reserved=3
calls_nan: local_http=3, reserved=3
calls_inf: local_http=3, reserved=3
under_price: local_http=1, reserved=1
```

9 个 `xfail(strict=True)` 是上述已确认缺陷的验收断言；修复后若意外变为 XPASS，需移除相应 xfail 标记并重跑。测试文件：`finetuning/tests/qa/test_t05_budget_boundaries.py`。没有修改生产代码。

## T08 固定版本验收准备

收到 MAIN 指定的 T08 commit 后，仅在本 QA 工作树测试：教师 mode/schema、提示词的不可信正文边界、证据与估计标记、无 COT 归档、有限修复及原答案保留、超时和错误恢复、缓存与恢复、usage/费用记录。使用假教师和本地 SQLite，不接真实 API 或模型；模拟标签不得视作训练资格。100 条同源分层配对及真人逐字段校准仍标 **NOT_RUN / BLOCKED**，不得以模拟统计替代。
