# T23 两模型四组对照：独立 QA 验收准备

- 准备基线：QA `7a89d8f`；只读核对主方案 §10.1、T23、T16 任务，以及 MAIN `b9ed5e6` 已提交证据。未检出或测试 DEV 未固定的四组实现；本文件是待执行矩阵，不是通过报告。
- 当前真实输入状态：T10 冻结 Gold、两模型质量基线、T15 完整训练 adapter、T16 真实 validation/final 四组均无可用证据。MAIN `b9ed5e6` 只登记已集成版 758 项微调和 154 项后端全回归、工程合并/短 CPU smoke；不提供真实 Gold、训练或目标 CPU 结果。因此本轮真实四组质量/选型 **BLOCKED / NOT_RUN**。

## 固定版本到达后的验收矩阵

| 关卡 | 必须核的实际输入/产物 | 最小反例和预期 |
| --- | --- | --- |
| 数据与阶段隔离 | 两模型各自四组 × direct/layered 共用 T10 Gold 原始标注、同一 validation 身份/顺序、同一评测规则指纹；validation 来自已审 T11 pack，final 先核 T16 validation 报告和冻结候选，再加载模型。`dataset_role`、`dataset_sha256`、Gold manifest、case ID 及 request/source 身份分别绑定 | Gold 与 validation 交集、相同 hash、同名不同来源误并、调换一条参考答案/模式/切片、final 缺 freeze 均在加载前拒绝；validation 不得读取 Gold 作配置选择 |
| 八组结构及严格交付边界 | 每模型独立 `base/base_rag/finetuned/finetuned_rag` 四组，均有 direct/layered 两路线、固定分母/失败行；0.6B 使用原 T16 严格候选门，0.8B 使用独立 T23 对照身份，不混入 T16 严格 0.6B 选择或 T20 发布候选 | 缺任一组/路线、0.8B 把 `Qwen/Qwen3-0.6B` 声明套在实跑模型上、仅复制 0.6B 四组报告/adapter 均拒绝；真实组缺失时报 BLOCKED，不补零或伪成功 |
| 执行与 adapter | 每组 `ablation_binding` 的 `base_model_revision`、`backend_sha256`、`profile_sha256`、`tokenizer_sha256`、`prompt_sha256`、`decoding_sha256`、`model_input_policy` 与实际 runner 输入一致。fine-tuned 逐路线绑定同模型 T15 完整 pilot、PEFT adapter safetensors/config SHA 和 `adapter_route`；同路线无 RAG/RAG 的 adapter 相同 | 只改 manifest 冒充实际模型/adapter、direct/layered 交叉 adapter、两 fine-tuned 组同路线用不同 adapter、旧/模拟 smoke 冒充完整 pilot 均拒绝。0.8B 实际 native text 模板不得借用 0.6B 专属 `enable_thinking=False` 调用 |
| 跨模型逐病例配对 | 对同 `case_id`、route 核 request SHA、source ID/version/raw hash、原文、Gold answer、mode、strata/challenge_tags 与逐条顺序；同 seed/temperature/输出上限/timeout 和指标程序。记录两 tokenizer 的实际输入/输出 token 数、共同可容纳与单边/双边超长桶、finish_reason 和截断 | 同名异来源被折成一行、换一条原文或 Gold、只挑较好一次运行、超长从分母删掉均拒绝；不同 tokenizer 的 token ID/hash **允许不同**，不能仅凭相同数值上限声称文字覆盖相同 |
| 跨模型、跨路线 RAG | 两模型使用同一 T13 合格索引/文档快照和同一查询；对每个病例/route 逐位比较 `used_sources` 数组的角色、source ID/version、family、raw hash、start/end，及实际送模型的检索上下文顺序和文本 SHA。核 T14 `routing.model_messages_sha256` 与真实输入；0.6/0.8 模型特有模板包装可不同，但引用语义/来源必须相同 | 只给相同 `index_sha256` 却换 top-k 顺序、丢 primary、换 snippet range/版本/hash、从 Gold 原文偷填 name-only 输入、RAG 行缺检索失败或耗时，均拒绝或留失败分母。无结果/多版本/离线病例各有固定终态 |
| 指标与门 | T12/T14 同规则指纹及 raw/final 固定分母；按 route/mode/挑战切片报告 schema、食材 F1、数字单位、关键漏边、来源支持、自动通过/回退、延迟/输出长度和缺测。source-support 只能消费逐预测绑定的真实审核记录 | 人工来源审核缺失、Gold 伪造、空或全拒答称 100%、缺时延/token 填 0、只有 Toy/模拟标签时保持 NOT_RUN/BLOCKED。T23 严格 0.6B 达标与允许 0.8B 的比较结论分列 |

现有 T16 manifest 的 `ablation_binding` 字段为 `dataset_role/dataset_sha256/base_model_revision/backend_sha256/profile_sha256/tokenizer_sha256/prompt_sha256/decoding_sha256/model_input_policy/adapter_sha256/index_sha256`；T14 RAG 行还有有序 `used_sources`（`role/source_id/source_version/family_id/raw_hash/start/end`）、`routing.model_messages_sha256`、`prompt_token_delta`。这些是**核对入口**，不能仅比较声明：必须重算文件 hash、逐行 row 和实际 runner/retriever 输入。T16 当前 `run_paired_ablation` 明确只接收 `Qwen/Qwen3-0.6B`；该限制应继续保护严格交付，T23 0.8B 需要独立实验绑定。

## 可复用 fixture 与首批用例

- `finetuning/tests/qa/test_t16_ablation.py`：四组 × 两路线固定 N、manifest 漂移、Gold 答案/模式/切片篡改、validation/final 数据隔离。
- `finetuning/tests/qa/test_t16_wiring.py`、`finetuning/tests/test_ablation_execution.py`：已审 validation pack、同 canonical Recipe、final 加载前 freeze 与全四组配置检查、逐路线真实 adapter 证明及 Toy runner 接线。
- `finetuning/tests/qa/test_t23_comparison.py`：两 tokenizer 共同覆盖、截断和规则指纹；`finetuning/tests/qa/test_t14_routing.py`：primary 证据、离线/预算、缺时延分母；`finetuning/tests/test_rag_routing.py`：T14 逐病例检索与来源记录。旧自编 fixture 只能测工具，不是外部人审/模型质量。
- 首批固定版用例：① 0.6/0.8 八组同 case/route 且不同来源不合并的正例；② 某模型缺一组/一路线拒绝；③ validation 与 Gold 交集及 final 未冻结在任何 runner 构造前拒绝；④ 仅改 manifest 的 adapter/模型身份拒绝；⑤ RAG 相同 index 但首/次 chunk 交换或一个 range/hash 改变拒绝；⑥ name-only 偷喂 Gold 原文拒绝；⑦ 0.8B 路线保留 Qwen3.5 默认空 think 前缀、无思考正文，不传 Qwen3 专属模板参数；⑧ 同病例不同 tokenizer 长度/截断仍入原分母；⑨ 0.8B 不可被严格 0.6B T16/T20 候选门接受；⑩ 缺真实 Gold/审核/完整 adapter 时 CLI 无产物 fail-closed。

固定 DEV SHA 到达后先核它实际实现的范围，再选用上述 fixture 做最小可复现正/负路径，运行相关定向测试与 Ruff。真实 Gold、训练及质量数据未到前，不运行目标训练或把模拟四组记为验收通过。
