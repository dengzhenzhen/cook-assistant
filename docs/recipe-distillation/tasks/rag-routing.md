# T14：RAG 路由、上下文与拒答

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：RAG路由工具已独立QA通过并集成；真实Gold/审核KB0，配对质量/延迟未运行，整项BLOCKED。
- 范围：首版。
- 前置任务：[T07](./output-contract.md)、[T12](./evaluation-harness.md)、[T13](./rag-index.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

将原文抽取与菜名查找分开路由，避免检索配方覆盖用户输入。

## 实现方案细节

1. 完整正文仅补充术语/规则；仅菜名优先检索已审核版本，无匹配再按配置搜索或返回资料不足。
2. 组装 1～3 个短片段并标明来源与角色，优先保留用户原文；加入无关与冲突检索负例。
3. 定义同名多版本的选择流程；未知菜名不直接补全配方；离线时不暗中调用云端。
4. 原模型+RAG 与原模型基线配对评测，记录检索耗时和 prompt 长度增量。

## 交付物

- 路由与上下文模板。
- 检索增强配对评测报告。

## 验收准则

- [x] 自编冲突/无关参考验证正文仍为唯一配方事实来源；未知菜名明确资料不足。真实模型遵守程度未测。
- [x] 自编 fixture 验证菜名、全文、无匹配、多版本选择、离线与超预算路径。
- [ ] 输出携带实际使用来源，并有原模型+RAG 质量和延迟报告。
- [ ] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 2026-11-20 T14-QA-003：菜名路径把 primary 已审核来源的 ID/version/role/range/hash 纳入实际模型 `retrieval_context`；完整正文仍在 `source_text`，不重复放长 snippet。参考字符预算只裁正文路径的可选术语片段，primary 元数据计入完整 prompt token 预算；超 token 预算则拒绝。外层 `used_sources` 与实际消息保持一致。

- QA 修复验证：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests` → 214 passed；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed；QA ccce05c 的两条严格反例在临时副本去 xfail 后与开发 T14 回归共 8 passed，未调用网络或真实模型。

- 2026-11-19 QA 修复：T14-QA-001 完整审核来源进入模型原文时始终保留 primary `used_sources`，小参考字符预算只裁可选 snippet 元数据；若完整 prompt 仍超 token 预算则明确拒绝。T14-QA-002 共享本地 OpenAI 兼容 runner 改用 `httpx.Client(trust_env=False, follow_redirects=False)`，阻断环境 `HTTP_PROXY` 转发，可注入内存 MockTransport。四组配对报告新增整体与 mode/input-class 切片：检索/模型延迟、固定 tokenizer prompt token 与增量、provider 输入输出 token 的 observed/missing/均值/p50/p95；真实样本 0 时保持 `N/A`。实际模型基线仍未运行。

- 负责人 / 日期：DEV / 2026-11-19；离线工具阶段。
- 配置及数据版本：`t14-1.0` 路由、`t14-context-v1` 提示词与哈希、`t14-routing-v1.json`；基础模型固定 T12 `request_only_base`，增强组使用 T13 `experiment` 索引。T11 T07/T01 响应契约保持。正文的原始 T01 text 始终作为唯一 source_text，T13 审核候选仅提取原文已有术语，不能替换用户食材/用量；菜名只从精确菜名/目录别名选已审完整原文。同名多版默认 `needs_human_review/ambiguous_source`，显式 source ID/version 才选择；无匹配和离线无搜索返回 `insufficient_information/source_not_found`，BM25 分数不解释为概率。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_rag_routing.py` → 6 passed（全自编）；`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests` → 206 passed；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。CLI 缺真实 Gold 时 exit 2 `T10 frozen gold manifest is absent`，无模型请求或产物目录。
- 产物链接：[路由与四组配对模块](../../../finetuning/src/recipe_distillation/rag_routing.py)、[配对CLI](../../../finetuning/scripts/evaluate_rag.py)、[提示词](../../../finetuning/prompts/t14-context-v1.txt)、[配置](../../../finetuning/configs/t14-routing-v1.json)、[自编测试](../../../finetuning/tests/test_rag_routing.py)、[使用说明](../../../finetuning/README.md#t14-rag-routing-and-paired-evaluation)。
- 已知限制与后续动作：真人 Gold 0、审核 KB 0、T13 真实100查询0，因此真实 base+RAG 四组指标/延迟均未运行。自编 fixture 只证实路由行为，不证明模型会遵守参考材料限制。T13 片段先受字符数约束，T14 使用固定 Qwen tokenizer 计算完整 prompt token 并在超预算时拒绝，绝不裁断原文；真实检索召回与搜索回退没有验收。在线搜索虽可配置，但本工具未注入云端适配器，默认关闭且离线不发请求。

## MAIN最新组件验收（2026-11-20）

- DEV 8226493 / QA7e23f15 / MAIN db63ab4：QA-001～003全部关闭，44定向通过；实际模型消息来源、预算及离线HTTP边界已测，真实配对NOT_RUN。
- 集成641 passed，详见[集成报告](../../../finetuning/reports/source-audit-routing-integration.md)。旧的待修/待补记录为历史；本节不将真实数据门槛勾选通过。
