# T12 独立 QA 验收矩阵（固定实现提交前）

- 日期：2026-11-19。依据 `docs/recipe-distillation/tasks/evaluation-harness.md`、`finetuning/METRICS.md`、T10 `REVIEW_GUIDELINES.md`、`gold_review.py` 的最终字段注释及独立 T10 终验。T12 尚无固定实现版本，本文件仅准备反例；不读取 DEV 未提交工作。
- T10 真人 Gold 为 **0**，因此原模型 A/B 真实基线、真实类别覆盖和 95% 不确定区间目前 **BLOCKED/NOT_RUN**。自编小样本只核对评测算式和输出结构，不产生质量结论。

## 固定版本到达后的检查

| 关卡 | 独立正反例与预期 |
| --- | --- |
| 样本集合与固定分母 | 固定同一 Gold 版本、请求 ID 和 A/B 解码参数。`N` 是所有不同请求，超时、取回失败、坏 JSON、拒答均占一个；重试不扩 `N`。`E` 仅 Gold 单篇、资料充分；Gold 缺信息/多菜仍在 `N`。`A` 仅最终 success、Recipe、Schema 与确定性图/资源校验均通过；`F` 包含实际升级模型/人工/其他求解器，普通 `retrieve_by_name` 取回不算 fallback。测首个固定时限内终态、fallback 成功/失败、主模型失败后 fallback 成功仍保留主模型失败。 |
| 空集与全拒答 | `N=0`、`E=0`、`A=0`、`F=0`、空 gold 实体、零条 asserted 字段均给 `N/A` 和明确计数，绝不报 100%。构造 `N=4,E=2,A=0` 全拒答，自动通过 `0/4` 与 `0/2`；两条有金标准食材的合格输入均计 FN，不能因没有预测而得到完美 precision/F1；Gold 缺信息的正确拒答只计相应识别率。 |
| 原始与最终层 | 保存主模型首次终态 `R` 的原始字节、解析/Schema 结果，与确定性转换及 fallback 后终态 `O` 分开。原始坏 JSON 经转换成功时 raw 仍失败；Schema 合法但语义错误分别计数。raw JSON/raw T07 Schema、final JSON/final Recipe Schema 的全请求分母均为 `N`；`valid/attempted_recipe_outputs` 仅是条件诊断，不能替代全量覆盖。每个指标均输出 numerator、denominator、excluded/undefined、数据/规则版本。 |
| 实体 F1 | 冻结 ID 归一化、等价词表和匹配规则，逐请求一对一匹配后跨 `E` 微汇总 TP/FP/FN，分别输出 raw 与 final。核对 `TP=1,FP=1,FN=1` 时 P/R/F1 均 0.5；拒答有两金标准食材增加 2 FN。空 Gold 食材案例不凭空给满分，转入拒答分类。宏平均或仅 accepted 计算不能代替微汇总。 |
| 数量、单位、时间 | 金标准 `state=explicit` 且有源 span 的数量、单位、时长分别计算 `correct_supported/gold_explicit`，再计算合并微率；缺失/拒答计错。`1千克=1000克` 可依冻结转换规则等价；`个`、`只`、`适量` 和无依据家庭量不得私自等价。estimated/unknown/missing 不混进 explicit 分母；操作 A 的时长不能借操作 B 的数字。raw/final 双报。 |
| 无依据新增 | 按最终实际断言的食材身份、量、时长、温度、设备、依赖逐字段核源 span；显式 `unsupported_additions=[]` 只是审核声明，不自动使模型新增字段受支持。结构 ID 和标为程序生成的 legacy Recipe 默认值不当来源事实；未标记的非结构性默认值须核。报 `unsupported_asserted/all_asserted_nonstructural`、`unsupported/N` 与 raw 对照；无断言时为 `N/A` 并提示需人工审核。 |
| 资料不足与选择性通过 | 缺来源菜名、非菜谱、缺关键时长应为 `insufficient_information` 且 Gold 兼容错误码、无伪造 Recipe；多菜未选择单菜时应为 `needs_human_review`，不混算 insufficient。报 `correct_insufficient/gold_insufficient` 按类切片，同时报 `A/N`、`A/E`、`F/N`、`fallback_success/F` 和 `semantically_correct_accepted/A`；全拒答不能用条件准确率遮蔽零覆盖。 |
| 关键依赖与约束 | T10 审核的 `critical_edges` 为唯一金标准，拒答合格请求把全部金标准关键边计漏；同时报总体 `missed/gold_critical_edges` 与 accepted 条件分母。用黄焖鸡泡发等反例核方向，缺边、错边、环、错误持锅/连续组分开计，资源不足可行性不等于标签无效。挑战集零未解决关键漏边仍需真人签收，不由自动 judge 独自放行。 |
| 切片、区间与复现 | 每个 mode、菜类、`normal/noisy/insufficient/continuous/unseen_name`、挑战类别及路线有分子/分母；类别零样本明确缺口，不用总分掩盖。预先选定并记录 95% 区间方法及适用条件，小样本/零分母给 `N/A` 和原始数；相同模型、Gold、规则、采样、超时与 seed 重跑逐样本记录可核对。A/B 使用相同请求 ID，保存原始输出、错误分类、tokens、耗时、版本与哈希。 |

## 真实门槛与后续验收边界

T10 工具的结构 QA-001～005 已在固定 `0ffcef4` 通过，但真实审核记录、真人 Gold、双人独立审核、T06 真人校准与 LIVE 教师候选仍各为 **0**。T10 注释提供食材、数量单位、时长、关键边、连续组的 `field_path/state/normalized_value/evidence` 和 `unsupported_additions`，不替代评测计算，也不能仅凭 reviewer ID 证明人审。没有冻结的真实 Gold 和预先冻结的匹配/容差/严重度规则，T12 仅可验算合成 fixture；原模型 A/B 基线及菜类/难例真实切片均不得标记通过。
