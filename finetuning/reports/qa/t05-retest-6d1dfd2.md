# T05 独立 QA 修复复测：6d1dfd2

- 日期：2026-11-18；DEV 修复 `df5c58f` 精确 cherry-pick 为 QA `6d1dfd2`。初验两项缺陷与失败证据见 `t05-56f39b1.md`（QA `5eb8afc`）；公开原文核查见 `t05-public-source-audit.md`。
- 结论：**T05-QA-001/002 关闭，采集工具与离线 IMPORT 局部验收通过；T05 全任务仍 BLOCKED**。本轮没有 DeepSeek 真实请求或付费调用，也没有每菜名 2～3 个独立来源。

## 缺陷复测

| 缺陷 | 独立结果 |
| --- | --- |
| QA-001：来源不足重复 Search | 一个完整来源但目标为 2 时，首次 `insufficient`；关闭并重新打开 SQLite、重建 client/collector 后，同 seed 第二次仍 `insufficient`，只记录 1 次 Search HTTP 200 / `billable=1`，Search 缓存 1 行，无第二次请求。成功但结果为空的 Search 也跨 SQLite 重开保存，只发 1 次请求。使用内存本地传输模拟 DEEPSEEK 持久化路径：Search 摘要需 Fetch 完整正文，首次 Search+Fetch 共 2 次，重跑不新增请求或费用尝试，原文保存在 sources。 |
| QA-002：live client 配模拟预算 | `DeepSeekClient` 未提供 MockTransport 时与 `CallBudget(simulated=True)` 组合，在 `Collector` 构造时抛 `ValueError: client transport and call budget modes differ`；`DeepSeekClient.request` 入口也检查模式。标准 CLI 的默认 0 调用、0 美元、未给 `--allow-paid` 路径 exit 1，连提供的不存在 key 文件也尚未读取，未创建 SQLite 或发出 HTTP。 |

额外边界：模拟 429 返回时设 3 次最大尝试但预算仅 1 次，实际只发 1 次请求并记录 1 次尝试，结果 `budget_exhausted`；未超预算重试。前次 408/429/5xx 有界重试、其他 4xx 终止、空/摘要/登录墙/私网 URL 拒绝、同域限速结果继续由 249 项全套测试及前次报告覆盖。

## 离线数据与验证

- 固定公开 60 条的 tracked manifest/Licence 校验沿用前次 60/60 结果；本轮用已存在的 QA 新 SQLite 再跑标准 IMPORT，`imported=0, errors=[]，deepseek_calls=0`。sources=60、tasks=60、API attempts=0。IMPORT outcome 为追加式审计行，第三次运行后累计 180 行（首次 60 `imported`，两次重跑各 60 `cache_hit`）；没有重复 source 或 task。
- QA 本地传输只在内存处理 HTTP，不建立外部连接。测试为覆盖真实持久化分支而让自定义 `httpx.BaseTransport` 走 `DEEPSEEK` 模式；其中的 `allow_paid=True` 只作用于此隔离测试，不能作为真实付费集成证据。SQLite 费用行的 `actual_cost_usd` 仍为 NULL；没有把模拟费用称作真实费用。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t05_collection.py finetuning/tests/test_collection.py --tb=short
→ 26 passed in 3.19s。

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests --tb=no
→ 249 passed in 7.78s。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests
→ All checks passed!。

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/collect_sources.py --database finetuning/artifacts/t05-qa-import.sqlite import /root/cook-assistant/finetuning/data/public-candidates/howtocook-58c1b9af7900a9489c340bca39ef94a9a62314b1.jsonl
→ imported=0, errors=[], deepseek_calls=0；sources=60，tasks=60，collection_attempts=0。

collect_sources.py --database finetuning/artifacts/t05-qa-zero-budget.sqlite deepseek --seed-id zero --dish-name 测试菜 --license-basis test --api-key-file /tmp/t05-nonexistent-key
→ exit 1，`live API requires --allow-paid and positive call and USD limits`；无 HTTP、无数据库创建。
```

## 外部阻塞

- 未获授权进行 DeepSeek live Search/Fetch，因此真实鉴权、响应、费用、源站重定向及跨运行付费缓存尚未实测。
- 固定 60 条仅来自同一 GitHub 仓库/域名，尚未满足每菜名 2～3 个独立来源；它们是未审核原文候选，不能当 T10 金标准或训练标签。DNS 解析终点及 DeepSeek 服务端实际 Fetch 落点也不能仅凭当前 Mock 结果判定。
