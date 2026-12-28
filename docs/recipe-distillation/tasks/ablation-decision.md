# T16：四组消融与方案决策

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：离线矩阵/冻结工具已实现；真实四组消融与方案决策 BLOCKED。
- 范围：首版。
- 前置任务：[T12](./evaluation-harness.md)、[T14](./rag-routing.md)、[T15](./lora-pilot.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

区分 RAG、微调和转换规则各自的收益，选定下一阶段候选。

## 实现方案细节

1. 在相同冻结评测集运行原模型、原模型+RAG、微调模型、微调模型+RAG；同时保留 A/B 输出路线对比。
2. 配对比较质量、关键依赖、自动通过率、回退率、总延迟和输出长度；记录样本数及小样本局限。
3. 按 T01 预登记门槛决定继续、修数据或调整任务边界；结合 [T23 两模型对比](./model-comparison.md) 的阶段结果；0.8B 对比不替代严格 0.6B 交付的独立达标结论。

## 交付物

- 消融矩阵与错误切片。
- 候选选择和后续决策。

## 验收准则

- [ ] 四组报告使用同一数据版本、指标实现和推理配置，差异项明确列出。
- [ ] 候选达到总方案质量门槛或有明确阻塞清单；不能以高拒绝率冒充高准确率。
- [ ] 形成继续/停止/补数据的书面决策，测试集未参与配置选择。
- [ ] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 负责人 / 日期：DEV，2026-11-28。
- 工具版本：`t16-ablation-1.0`；模板 `finetuning/configs/t16-matrix-example.json`。
- 用法：`PYTHONPATH=backend:finetuning/src python finetuning/scripts/ablation.py matrix --spec <spec.json> --output <new-report.json>`；随后仅用 validation 报告调用 `freeze-validation --report ... --candidate ... --reason ... --output ...`，最终 Gold 报告调用 `assess-final --report ... --freeze ... --output ...`。输出路径已存在时拒绝覆盖。
- 输入必须为四组 × direct/layered 的 T12/T14 逐样本报告，绑定相同数据版本、规则代码指纹、case 顺序、Gold 答案、base revision、后端、prompt、解码参数；适配器和索引仅在相应组出现，且两组共享同一 SHA。实际报告需额外带 `ablation_binding`，键见 `ablation.py`；T12/T14 旧报告缺此绑定会被拒绝，不能事后只改 manifest 视作实际执行证据。训练和 RAG 生产者需在运行时记录 adapter/index/model 输入绑定。validation 报告必须声明 `dataset_role=validation` 且不得给 Gold 目录；final 必须通过 T10 `_gold_snapshot` 核对至少 300 条冻结 Gold 和逐条 case 身份。
- 输出保留每样本四组状态、错误、回退、总延迟、输出 token、截断标记，T12 原始/最终固定分母指标及模式/类别/挑战切片；缺 token 或延迟记 missing，不补零。来源支持审计必须使用逐预测绑定的外部审核记录，未完成则阻断选择。验证报告可记录人选候选和理由，不自动选优；冻结记录绑定 validation 报告与候选运行 SHA。最终评估逐项核对冻结的模型、提示词、解码、adapter 和索引配置。验证集与最终数据集分别绑定各自报告，快照哈希或 case ID 重叠均拒绝。最终四组报告须逐条匹配冻结 Gold 的参考标签、请求模式和切片。
- T01 质量门槛逐 route 检查 raw JSON、Recipe schema、食材 F1、数字/单位/时长、资料不足、关键漏边和来源支持；分母空记失败/待证。自动通过/回退目标、目标 CPU、关键依赖真人签收、T23 严格 0.6B 结论当前没有可核验证据，最终评估保持 BLOCKED。0.8B 工程兼容与质量比较不能替代严格 0.6B 结论。外部自报 `VERIFIED` 不会直接消除这些阻断。
- 自编小样本测试只验证配对、错配拒绝、缺证据阻断、候选冻结与数据隔离；实际 Gold=0，四组真实报告=0，真人来源审核=0，最终方案未选定。T01 真实目标和性能证据冻结后需补各外部证据的专用核验器，再做最终人工决策。

### T16 运行记录接线

`finetuning/scripts/run_ablation.py` 是受守卫的本地执行入口。每次运行一个 base 或 finetuned 变体，产出该变体的无 RAG/RAG 两组及 direct/layered 路线；两次运行组成四组矩阵。validation 必须给 direct/layered 两份 T11 pack 与对应审核记录；工具按 pack 文件 SHA、审核文件 SHA、source/raw hash、请求、完整 messages/答案逐条核对，拒绝自编 fixture 和未批准审核。final 必须给 T10 冻结 Gold、T03 数据库，以及先前 validation 矩阵报告和候选冻结记录；在模型加载前检查两阶段不重叠。两阶段都要求 T13 可实验索引、固定 tokenizer/catalog，并做来源/家族/hash/近重复排除。

执行使用固定本地 native text runner；HTTP 后端、只写 manifest 的 adapter 声明不能取得 T16 合格记录。fine-tuned 变体分别加载 T15 **direct** 和 **layered** 完整试点的 LoRA adapter，核对 pilot route、模型版本、adapter safetensors/config SHA，实际通过 PEFT 加载后才写每路线 provenance。无 RAG 与 RAG 的同一路线共享该 adapter；矩阵要求 fine-tuned 两组的逐路线 adapter SHA 相同。成功模型调用保留实际输入执行记录，失败仍保留分母。`run_ablation.py --help` 列出全部路径参数；模板配置与矩阵命令见上方。现在没有真实合格 T11/Gold/T15 产物，故未调用本入口，不存在真实消融结果。

T16-WIRING-QA-001/002 修复：final 在 Gold 访问前先核冻结模型 revision，Gold 与索引快照读完后、tokenizer 和 runner 加载前再重算冻结矩阵的四组解码、profile、prompt、索引及逐路线 adapter 文件/pilot SHA，并计算真实 Gold case ID 与冻结 validation case ID 的交集。validation direct/layered 的 Recipe 正例按各自 T07 route 转换后比较同一 canonical Recipe；非成功项比较完整拒答要素且拒绝夹带 output。此处只保证本地快照与运行配置的一致性，不认证外部真人身份；本轮仅自编格式 fixture 和 Toy runner 测试，真实 Gold/模型仍未运行。

### 2026-12-23 工程决策：先修数据，暂不冻结

08aabf0 上按 receipt 核对同一批 16 条短文本，逐条用 service.completion_json.strict_completion_json 检查原始预测，再用 score_app_smoke.assess 对照原菜名。下表每列均以 16 为分母，各列依次增加条件。输入取 artifacts/app-2k-eval-v1 的 base 与 adapter、app-2k-q35-v1 和 app-2k-q35-lora-v1 的 base。没有使用任何补边副本。

| 组别 | 严格 JSON 对象 | 加 App 解析 | 加默认厨房排程 | 加菜名一致 |
| --- | ---: | ---: | ---: | ---: |
| 0.6B 原模型 | 6 | 3 | 3 | 3 |
| 0.6B LoRA | 16 | 14 | 13 | 11 |
| 0.8B 原模型 | 14 | 0 | 0 | 0 |
| 0.8B LoRA | 16 | 12 | 10 | 9 |

两套 LoRA 分别有 5 和 7 条未通过联合检查。即使通过也可能漏掉腌制、焯水等前置动作，不能据此统计真实自动通过率或回退率。0.6B 基座 10 条重复键，故与旧宽松 JSON 分数不同。保留 0.6B 用于本地合并验证，暂不扩大采集或上线。应在新训练资料中补足持有和释放资源、准备动作与主步骤的关系，避免将本验证集原文和补边结果回流训练。

这里的四行是两个模型各自微调前后的工程比较。两条 RAG 分支、直接和分层路线的正式矩阵、冻结 Gold、食材与数量质量、无依据新增、资料不足识别、真实服务回退、延迟与目标机器预算均未验收。未批准正式 T17 转换。
