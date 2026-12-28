# T14 固定版独立 QA 初验：d6750f8

- 日期：2026-11-19。业务固定 DEV `d6750f8`，QA 树对应 cherry-pick `d36cc5c`。范围：T14 路由、上下文、配对评测与复用的 T12 本地 runner；仅自编 T07 示例和 Mock HTTP transport，无真实网络、真实模型、API key 或真人资料。
- 状态：**工具局部未通过**。下列两项严格 `xfail` 均以 `--runxfail` 证实失败；不是已验收通过。真人 Gold **0**、审核 KB **0**、外部100查询 **0**，真实四组配对质量和延迟 **NOT_RUN / BLOCKED**。

## T14-QA-001（P1，OPEN）：已使用完整审核来源却丢失使用来源记录

- 复现：自编已审 `番茄炒蛋` 来源 `qa-source`、version 1，`retrieve_by_name`，`max_reference_chars=100`，真实来源 55 字符，引用 JSON 261 字符；`max_prompt_tokens=16384`。运行 `test_selected_source_must_remain_auditable_when_reference_budget_is_small`。
- 预期：若完整来源仍进入 `source_text` 和模型输入，`used_sources` 至少保留 source ID/version/family/raw hash；或者路由明确因来源引用预算不足而终止。不能把实际使用来源报告为空。
- 实际：`state=ready`，`source_text` 与模型输入均为已审完整原文，但 `retrieval_context=[]` 且 `used_sources=[]`。`route_request` 的引用预算循环同时 `pop()` 掉来源审计条目；后续 `rag_row` 将空来源落盘。提示词仍另含完整来源，因此来源数与真实输入失配。
- 影响：小字符预算的 name-only RAG 样本无法追溯实际检索来源，会让配对报告误称未使用 KB。测试 `--runxfail` 的精确失败为 `assert [] == [{role: selected_recipe_source, source_id: qa-source, ...}]`。

## T14-QA-002（P1，OPEN）：离线本地模型请求继承 HTTP_PROXY

- 复现：只设 `HTTP_PROXY=http://127.0.0.1:38081`、清空 `NO_PROXY`，模型 endpoint 为 `http://127.0.0.1:38082/v1`；猴补 `httpx.Client._init_proxy_transport` 为内存 `MockTransport` 并记录其 proxy URL。运行 `test_offline_local_runner_does_not_select_environment_proxy`。拦截在 socket 前完成，绝无联网。
- 预期：T14 `offline=true` 且 T12 endpoint 只允许 loopback 时，模型请求应直连 loopback，不能被环境代理转发。
- 实际：`OpenAICompatibleRunner` 通过 `httpx.post()` 默认 `trust_env=True`，选择 `http://127.0.0.1:38081` 代理。`--runxfail` 的精确失败为 `assert ['http://127.0.0.1:38081'] == []`。若代理地址为外部域名，则可越过本地 endpoint 约束；本次仅用 loopback 假地址证明选择行为。
- 影响：离线承诺与模型输入本地性无法成立。T12 公共 runner 也受此影响；T14 复用该 runner，故列在 T14 发现。HTTP 重定向默认不跟随，未见相同跳转路径；此项仅针对代理继承。

## 已覆盖与未覆盖

- 开发固定版 6 个自编路由测试通过，覆盖全文原文优先、已审唯一/别名、多版本消歧、未知离线拒答、token 超预算、同 case base/RAG 输入差异及缺 Gold 保护。独立反例补查了实际来源审计与代理配置。静态核对 T14 CLI 仅接受 T13 `experiment_eligible=true`、`purpose=experiment`、Gold manifest hash 和 `query_count>=100`；真正 100 条外部审核查询、真人 Gold、已审 KB 均不存在，不能把静态门槛当实测质量。
- `prompt_token_delta` 由传入 tokenizer 计算；自编测试使用 ByteTokenizer，仅验证调用和数值路径，真实固定 tokenizer/模型延迟与质量未运行。未检索到索引或无匹配时不走云端 Search/Fetch；T14 `search_enabled=true` 且 `offline=false` 目前也只是 `not_configured` 终态，无在线搜索适配器。
- T14 的逐样本行有 `retrieval_latency_ms`、模型 `latency_ms`、prompt token 增量，但聚合 `reports` 当前没有延迟切片或区间；真实配对实验报告仍需在数据就绪后验证与补齐。这里作为验收缺口记录，不借自编耗时宣称真实延迟。

## 验证

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_rag_routing.py finetuning/tests/qa/test_t14_routing.py
6 passed, 2 xfailed

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --runxfail finetuning/tests/qa/test_t14_routing.py
2 failed（均为上列预期反例）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t14_routing.py
All checks passed
```
