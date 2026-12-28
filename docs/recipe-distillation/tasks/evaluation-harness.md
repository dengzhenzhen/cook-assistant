# T12：统一评测工具与原模型基线

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：来源审计及评测工具已独立QA通过并集成；真实Gold/来源审签/模型基线0，整项BLOCKED。
- 范围：首版。
- 前置任务：[T02](./environment-lock.md)、[T07](./output-contract.md)、[T10](./gold-review.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

在训练前建立可重复的质量、覆盖和延迟评测，避免只比较主观输出。

## 实现方案细节

1. 实现 JSON/Schema 合法率、实体 F1、数字单位归一化、无依据新增、资料不足识别及自动通过/回退率。
2. 固定匹配规则：ID 归一化、字段等价和关键依赖审核；同时计算原始输出与转换后结果，禁止静默修复掩盖错误。
3. 在金标准上跑原模型 A/B 路线，保存逐样本输出、错误分类、输入输出 token 和耗时。
4. 提供小样本离线自检，涵盖正确、错误和拒答；评测生成参数与未来线上一致。

## 交付物

- 评测入口与指标定义。
- 原模型基线及逐样本错误报告。

## 验收准则

- [x] 自编正反例验证固定分母、空输出、完全拒绝、超时、非成功识别、单位等价与关键漏边。
- [ ] 形成原模型 A/B 基线报告，可按菜类和难例切片。
- [ ] 基线入口已固定同一配置与 source-bound case ID，设计记录逐样本原始输出、错误、token 和耗时；真实可复现基线仍待 Gold 与运行。
- [ ] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 2026-11-20 指标规则指纹补齐：每条 T12/T14 预测、冻结评测 manifest、汇总报告与逐断言来源审核记录绑定评分/转换/语义代码文件内容 SHA 和 Pydantic/OR-Tools 版本。读取与人工审计入口拒绝无指纹或与当前规则不一致的旧产物，不能仅凭 `t12-1.0` 声称同指标程序；若规则变更，须用新实现重评分或重跑后再比较。规则指纹不含仓库 HEAD 或文档文件。

- 2026-11-19 T12-QA-006/007 修复：来源审计的 `supported` 份数需要引用匹配的人份数字；hold 需要资源、数量、起止操作及顺序依据；连续组需要全部操作、连续提示及非零间隔依据。未认识的字段不再凭任意有效跨度放行。g/kg、ml/l 的 Decimal 换算清除无意义尾随零，`0.5kg=500g`、`2.0g=2g`。这些是机器可核的最低证据条件，仍需外部审核者判断复杂语义；真实逐断言人审和 Gold 均为 0，真实来源支持率保持 `NOT_RUN/BLOCKED`。

- 来源支持工具验证：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_source_support.py finetuning/tests/test_evaluation.py` → 19 passed（自编）；全 `finetuning/tests` → 213 passed；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。QA 76a2e6b 的严格反例临时副本 16 passed；无真实 Gold/逐字段人审数据，来源支持真实率未计算。

- 2026-11-19 来源支持率补齐（工具阶段）：新增版本化外部逐预测/逐断言审计 `t12-source-support-1.0`。审核记录绑定 Gold 版本、评测 manifest SHA、source-bound case、configuration/route/raw-final、原始响应字节 SHA、解析/转换结果 SHA、实际模型输入原文 SHA 与来源 ID/version。断言分母从本次预测非结构事实重算，legacy 默认和 UUID 等结构 ID 排除；逐项 `supported` 必须有与输入原文匹配的跨度和基本字段/操作归属，`authorized_estimate` 必须有估计标记及外部授权，`unsupported` 有解释，unknown/缺审/重复/旧输出均使真实比率 `N/A`。raw/final、mode/类别/来源/路线切片及 95% Wilson 区间单列，旧 Gold 差异 proxy 保持诊断名称，不替代来源率。队列模板明确 `UNREVIEWED_TEMPLATE`，工具不能认证 reviewer 真身；当前真实外部审核记录 0、实际无依据新增率 `NOT_RUN/BLOCKED`。T12-QA-005 另修：raw JSON 即使缺顶层 claims、Schema 失败，也只按现有合法字段给食材/数量原始分，final 仍失败；未放宽 T07。

- 2026-11-19 T12-QA-004 修复：原模型 base 固定 `request_only_base` 输入策略。`extract_text` 只使用 T01 请求正文，`retrieve_by_name` 无检索时 `source_text:null`；Gold 原文仅供评分，独立于模型输入并不写入逐样本文件。`paired_evaluate` 的显式供源路径标为 `given_source_diagnostic`，不计普通 base 消融。name-only Gold 仍留在 N/E 与逐类分母，绝不凭隐藏原文给模型预先提供答案。自编/QA 精确反例通过，真实 Gold 基线未运行。

- 2026-11-19 QA 修复：T12-QA-001 同名操作的关键依赖按来源证据跨度区分，缺跨度时以局部 ID 保守匹配；唯一名称仍允许任意生成 ID 归一化。T12-QA-002 raw T07 合法字段先投影计分，再尝试证据转换；转换失败只使 final 层无 Recipe，不能抹掉 raw 食材/数量。T12-QA-003 逐条保留 `usage:null`，汇总 `usage_coverage`、`usage_missing_requests` 与成功调用的缺口，前置失败仍占 N。自编及从 QA0196ec5 读取的严格反例共 23 passed，全 finetuning 196 passed、Ruff 全目录通过；真实基线依然未运行。

- 负责人 / 日期：DEV / 2026-11-19；工具阶段。
- 配置及数据版本：`t12-1.0`，基线配置 `t12-baseline-v1.json`，复用 `t11-response-1.1` 与 T10 冻结 Gold；只允许 loopback OpenAI-compatible endpoint。实际模型权重/服务未运行。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_evaluation.py` → 8 passed（全部自编 fixture）；`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests` → 188 passed；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。用空 SQLite 文件作为占位运行 CLI，缺少真实 Gold 时 exit 2 `T10 frozen gold manifest is absent`，没有创建版本目录或进行 HTTP 请求。
- 产物链接：[评测模块](../../../finetuning/src/recipe_distillation/evaluation.py)、[非交互基线入口](../../../finetuning/scripts/evaluate_baseline.py)、[固定解码配置](../../../finetuning/configs/t12-baseline-v1.json)、[自编测试](../../../finetuning/tests/test_evaluation.py)、[使用说明](../../../finetuning/README.md#t12-offline-evaluation-and-paired-local-baseline)。
- 已知限制与后续动作：真实 Gold `0`、真人 T10 签收 `0`，A/B 原模型基线和真实质量/延迟均 `NOT_RUN / BLOCKED`；合成 fixture 通过率不构成质量报告。无依据新增目前用 Gold 断言差异作保守代理，需人工源文审计；最终接受正确性、关键边放行和性能目标仍待真实 Gold 与真人复核。Wilson 95% 区间仅为二项比率近似；微 F1 区间为近似诊断，不用于放行。

## MAIN组件记录（2026-11-19）

- T12 DEV bbc8711 / QA2c114e3 / MAIN b61b2bf，27项定向通过；后续QA-005与MAIN-006仍OPEN。Gold差异仅proxy，实际source-support指标尚未实现消费，不能视为整项已验收。
- 集成全回归604 passed，详见[集成报告](../../../finetuning/reports/evaluation-retrieval-integration.md)。保留历史开发/QA记录，以当前未完成项为准。

## MAIN最新组件验收（2026-11-20）

- DEV e0bbc7d / QA3210b3e / MAIN db63ab4：QA-001～007和来源审计实现缺口全部关闭，52定向通过；外部声明消费CLI已测，真实来源支持率/真人身份不由测试证明。
- 集成641 passed，详见[集成报告](../../../finetuning/reports/source-audit-routing-integration.md)。旧的待修/待补记录为历史；本节不将真实数据门槛勾选通过。
