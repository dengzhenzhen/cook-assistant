# T23 0.8B 导出独立 QA 准备

准备依据：已提交 MAIN `c296e15` 的主计划、T23 与 T17 任务，现有 `t23_matrix.py`、`t17_export.py`、`t17_stage_run.py`、`t17_regression.py`。本文件只列固定版到达后的验收方法；没有读取或测试 DEV 草稿。当前真实 Gold、完整训练、四组质量矩阵与真人选型均为 **0 / NOT_RUN / BLOCKED**，原始 0.8B 权重的转换和短提示工程 smoke 不构成训练后导出证据。

## 固定提交的首批验收矩阵

| 关卡 | 正向证据链 | 最小负例及预期 |
| --- | --- | --- |
| 候选选择 | T23 双模型四组报告由两个 T16 `compare()` 输入重算；两模型同冻结 Gold、规则、病例顺序，两个路线分别有完整 pilot/receipt。0.8B 导出决策须指向其矩阵中 `finetuned` 或 `finetuned_rag` 的明确 route，并绑定该组真实 `execution_by_route` 的 pilot、adapter 权重与 config SHA；人工选择有独立签收及报告 SHA。 | 只有自报 winner/`REVIEW_REQUIRED`、缺一臂/一路线、改候选或从 0.6B 抽取 adapter、换另一 0.8B route 的 adapter、只重算选择 JSON 的自身 hash，都不得越过模型加载门。严格 0.6B 的单独达标结论不得被 0.8B 替代。 |
| 完整训练及模型文件 | 复用跨架构 `verify_real_pilot_artifacts()` 和 T23 `.t23-trials` 审批/预算绑定，核 0.8B 原 checkpoint 固定 revision、全部分片/index SHA、文本专用 config/tokenizer/template、LoRA safetensors/config、曲线、reload、热账本；输出 manifest 记录每个实际文件 SHA/大小及许可证。 | 少一分片、错 index、空/非 LoRA adapter、只报 `real_model_training=true`、缺验证曲线/重载/账本、审批不匹配或源文件在 preflight 后变动，均在 merge/convert 前拒绝且不留可批准产物。自编完整格式仅测试结构，不能认证真实训练。 |
| 架构及本地执行 | 0.8B 路径使用固定 Qwen3.5 文本模型类与独立依赖锁，只加载文本权重；合并 PEFT adapter 后再转换，转换器/量化器/服务端为 T02 固定 llama.cpp SHA。0.6B 路径仍保留原 `AutoModelForCausalLM`、T02 严格 pin、`enable_thinking=False` 契约。 | 将 0.8B 文件交给硬编码的 T17 0.6B preflight 或沿用 0.6B 专属模板参数不得被默许；0.8B 导出不能放宽原严格入口。错模型类、视觉权重路径、网络回退、旧/错 converter 和量化器拒绝。 |
| 阶段产物 | 同一 route 的实际 adapter→merged HF→F16→Q8/Q5/Q4 有逐阶段文件 SHA/字节数、前阶段来源 SHA、tokenizer/特殊符号/template/停止条件及固定解码绑定；adapter 与 merged 使用同一冻结原文输入。若使用校准数据，仅可取 train，当前无校准应记 `null`。 | 修改已审核权重/tokenizer、跳级、交换量化输入、缺或空阶段文件、转换后模糊套用原模型 hash，均拒绝。无法本地加载的档位保持失败，不填推测性能。 |
| 每阶段质量回归 | 对同一冻结 Gold 顺序和每条 route 真实预测，逐行绑定 stage/runtime/loaded artifact SHA、实际 prompt 与响应、source-support 审核；重算 adapter→merged、merged→F16、F16→Q8、Q8→Q5、Q5→Q4 差值。比较完整分母与失败/超时，人工逐阶段批准只可用于对应 report hash。 | 复制前阶段逐行结果并改 stage 名、改变病例/Gold/响应后重哈希、少一条或漏掉失败、无真人来源审核却自报通过，均不得批准。格式合法率、实体/数字、关键依赖、自动通过/回退及来源支持逐阶段单列；不能只凭最终量化总分。 |
| 回归与目标边界 | 旧 T17 0.6B 定向测试、预检与 CLI 拒绝路径保持；新 0.8B 定向测试用本地 Mock/自编 fixture 验证控制流。真实输出需要实际 0.8B adapter、Gold、CPU 推理和人工审核，T18 同目标 CPU 压测另计。 | 未经训练的工程 GGUF、Toy runner、未审批矩阵或少于真实病例门槛，不可形成正式量化质量/部署结论。0.8B 即便通过也不声称为严格 0.6B。 |

## 可复用接口和首批用例

- 现有 `t23_matrix._verified_trials()` 核四份 pilot、receipt、预算和两组 finetuned 执行 SHA；`verify_real_pilot_artifacts()` 核文件结构。测试夹具可从 `finetuning/tests/qa/test_t23_paired_trials.py` 与 `finetuning/tests/test_t23_matrix_budget.py` 取自编格式，分别篡改 0.8B direct/layered adapter 与 T16 选择绑定。
- 现有 `t17_export.preflight()` 约束严格 0.6B，且 `t17_stage_run` 与 `t17_regression` 记录并重算逐阶段真实执行。复用 `finetuning/tests/test_t17_export.py`、`test_t17_stage_run.py`、`test_t17_regression.py` 和 `finetuning/tests/qa/test_t17_export_evidence.py` 的拒绝/重放夹具；新增 0.8B 入口须独立测试模型 pin、加载类、路线和所选候选的 adapter SHA，不能直接解除原 0.6B 限制。
- 首批测试顺序：① 缺 Gold/T23 决策/四 pilot 时模型加载 spy 未触发；② 自编完整格式的 0.8B 正向预检并确认未启动真实转换；③ 交换 0.8B route、0.6/0.8 模型或改变 pilot/adapter/index/选型文件逐项拒绝；④ 阶段文件篡改、跳级、病例/审核记录变更重放拒绝；⑤ 原严格 0.6B T17 回归与 Ruff。实际质量测试只有真人冻结数据和完整训练产物到齐后才运行。

固定 DEV SHA 未提供前，以上均是**待执行**清单，不是 0.8B 导出通过报告。
