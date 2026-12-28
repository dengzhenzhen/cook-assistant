# T14 固定修复 1a1273d 独立复测

- 日期：2026-11-20。业务 DEV `1a1273d`，QA cherry-pick `e83c809`。自编 T07 文本、ByteTokenizer 与内存 HTTP transports；不使用真实 Gold、审核 KB、外部100查询、模型或网络。真实四组实验仍 **NOT_RUN / BLOCKED**。
- 结论：T14-QA-001 的落盘来源审计与 QA-002 的代理隔离已修复；新增 T14-QA-003/P1，故 T14 工具尚未全通过。旧 T12-QA-007 仍为独立待修反例，不计作 T14 失败。

## 修复复测与范围

- **T14-QA-001 CLOSED（来源审计）**：`max_reference_chars=100` 时 `source_text` 完整进入模型，`used_sources` 仍保存 selected source 的 ID/version/family/raw hash/span。配对行同样保留该 primary 来源；严格断言通过。
- **T14-QA-002 CLOSED（代理）**：设置 `HTTP_PROXY`、清空 `NO_PROXY` 后，拦截 `httpx.Client._init_proxy_transport` 未捕获代理；默认本地 client 的 `follow_redirects=False`。注入内存 transport 的 302 仅请求原 loopback URL 一次，模型名不符返回 `inference_failed` 且不暴露 content。T12 旧 MockTransport 测试已改由 `OpenAICompatibleRunner(config, client)` 注入，原内容/usage/超时/分母断言未弱化。
- 模拟两条同 route 配对病例（已审菜名与未知菜名）：base 均请求，RAG 未知无模型调用；RAG `performance.overall.N=2`，模型延迟/供应商 usage 各 `observed=1, missing=1`，检索延迟 `observed=2`；`by_mode`/`by_input_class` 分母保持。固定 DEV 测试的全文原文冲突隔离、多版本/未知/离线/预算回归一并通过。ByteTokenizer 只验统计线路，不代表真实 token 数或模型延迟。

## T14-QA-003（P1，OPEN）：预算剔除唯一来源引用后，模型看不到来源身份

- 复现：自编已审 `qa-source` v1，`retrieve_by_name`，`max_reference_chars=100`、`max_prompt_tokens=16384`；完整原文 55 字，引用 JSON 261 字。运行 `test_selected_source_must_be_identified_to_model_or_refused_when_metadata_does_not_fit`。
- 预期：若 route 为 `ready` 且模型收到已审全文，提示词应仍标明所选引用的 `role/source_id/source_version`；若固定预算连最小来源身份也容不下，应拒绝该路由。原 T14 验收要求片段注明来源与角色。
- 实际：`state=ready`，`source_text` 为已审全文；落盘 `used_sources` 已正确保留，但模型用户 payload 的 `retrieval_context=[]`，未见所选来源的 ID/version/role。系统模板叫模型使用“selected reviewed full source_text”，而所选版本身份只在模型输入之外。`--runxfail` 精确失败为 `assert any(...)` → False。
- 影响：来源审计记录与模型实际上下文不同；模型无法区分该全文来自哪个已审核版本。此项是 QA-001 修复后剩余的**提示词溯源**边界，不否定 QA-001 已修的持久化审计。

## 验证

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t14_routing.py finetuning/tests/qa/test_t12_evaluation.py finetuning/tests/test_rag_routing.py finetuning/tests/test_evaluation.py
40 passed, 2 xfailed（T14-QA-003、既有 T12-QA-007）

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --runxfail finetuning/tests/qa/test_t14_routing.py::test_selected_source_must_be_identified_to_model_or_refused_when_metadata_does_not_fit
1 failed（上列预期反例）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t14_routing.py finetuning/tests/qa/test_t12_evaluation.py
All checks passed
```
