# T12 原文支持率消费工具独立 QA 矩阵（实现前）

- 日期：2026-11-19；依据 `finetuning/METRICS.md`、T10 人审注释、T12 固定基线与主计划。当前 T12 仅输出 `unsupported_assertions_proxy`（预测与 Gold 答案差异）及 `source_support_manual_review_required=true`，**没有真实逐字段 source-support 率**；本文件只准备验收，不测试 DEV WIP。

| 关卡 | 独立反例与应有证据 |
| --- | --- |
| 实际断言分母 | 从**本次预测** raw/final 各自取食材身份、数量、单位、时长、温度、设备、依赖等非结构性事实逐字段建清单；分母为实际 asserted fields，不由 Gold 字段数或差异数代替。预测漏字段影响召回/FN，不自动算“无依据新增”；一个预测断言与 Gold 不同也不自动等于无来源支持。重复断言按定义去重或逐条计数，规则冻结。 |
| 绑定与防旧输出冒用 | 人工审核标签逐项绑定 Gold dataset/version、case ID（含来源身份）、direct/layered 路线、raw/final 层、预测原始字节 SHA、解析/转换产物 SHA、实际模型输入源文本 SHA、source ID/version 及审核规则版本。改一个输出字节、调换路线、变更检索来源或复用旧模型输出时拒绝；同查询不同来源不得合并。无来源/timeout/拒答案例的适用性明确。 |
| 原文与估计 | `supported` 需可在实际输入 raw 来源中核对 `start/end/quote` 与值、操作归属；RAG 参考若仅补术语不能支持覆盖用户量的事实。`estimated` 必须有明确授权和 T07 `estimated_fields`/理由，另列估计率，不冒充 source-supported 明示事实；unknown、missing、不可判定另列及原因。跨操作借数字、同名不同做法借来源、clean 新增但 raw 无依据均拒绝。 |
| 默认与结构字段 | 程序生成 UUID/局部 ID、明确标记的 legacy Recipe 默认值不入事实分母；没有标记为程序生成的温度、时长、设备等仍需审核。对同一候选分别给包含/排除默认项的可解释计数，避免用默认字段稀释 unsupported 比例。 |
| 空集与不确定性 | 无实际断言时 unsupported 比率为 `N/A`，报告 `0/0` 和 excluded/undefined 数，不报 0% 或 100%。按 raw/final、mode、输入类、来源、模型路线汇总 `unsupported_asserted/all_asserted_nonstructural` 及 `unsupported_fields/N`，给 95% 区间和真人复核数量；空切片显式缺口。拒答/坏 JSON 不应被凭空算成“无新增=完美”。 |
| 审核门槛 | 必须是外部真人逐条签收的版本化标签；模拟 reviewer ID/时间和本 QA 自编 fixture 只验工具，不能计入真实率。缺标签、重复标签、冲突未仲裁、非当前预测、source/hash 不匹配应阻断真实率发布或明确隔离，不可默认为 supported。T10 Gold 的 `unsupported_additions` 列表不代替对**模型本次预测**的独立核验。 |
| 代理与最终发布 | Gold 断言差异代理保留独立名称、分子分母和说明，但不能写成“无依据新增≤1%”。真实率只消费经上述绑定与真人核证的标签；与自动 A/N、A/E、条件 accepted 正确性和关键边真人签收并列，才能用于发布门槛。 |

真实 Gold、真实模型 A/B 输出及外部人工逐字段 source-support 标签均为 **0**；因此实际无依据新增率 **NOT_RUN/BLOCKED**，合成反例通过也不代表质量达标。
