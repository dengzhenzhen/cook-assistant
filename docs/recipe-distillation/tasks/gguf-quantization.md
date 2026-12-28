# T17：GGUF 导出与量化精度回归

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：离线导出、逐路线阶段运行与分阶段回归工具已实现；真实导出和量化质量验收 BLOCKED。
- 范围：首版。
- 前置任务：[T02](./environment-lock.md)、[T15](./lora-pilot.md)、[T16](./ablation-decision.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

产出可在 CPU 加载的模型，并验证导出、量化未引入不可接受退化。

## 实现方案细节

1. 合并 LoRA，先比较合并前后固定样本，再转换高精度 GGUF，最后分别量化 Q8/Q5/Q4。
2. 锁定 tokenizer、special tokens、聊天模板和停止条件；固定同一解码配置进行分阶段回归。
3. 若量化使用校准数据，只来自训练集合；为每个模型保存哈希、量化配置、大小和许可证信息。

## 交付物

- GGUF 候选与模型 manifest。
- 导出及量化回归报告。

## 验收准则

- [ ] 各产物均可离线加载生成，回答无模板泄漏或异常思考标记。
- [ ] 合并、转换、量化各阶段有可定位的质量差值，不仅比较最终模型。
- [ ] 选定量化版本达到质量门槛；不达标保留较高精度或返回训练阶段。
- [ ] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 负责人 / 日期：DEV，2026-11-29。
- 工具：`finetuning/src/recipe_distillation/t17_export.py`、`t17_stage_run.py`、`t17_regression.py`；入口 `finetuning/scripts/export_quantized.py`；配置格式 `finetuning/configs/t17-export-example.json`。所有示例路径为占位，不能当真实候选。
- 阶段顺序：`preflight --config ...` → `merge --config ... --output-root ... --version ...` → 对同一冻结 Gold 比较 adapter/merged 两阶段，取得绑定报告的人工阶段批准 → `convert --export-dir ... --quality-report ... --approval ... --llama-cpp ...` → 比较 merged/F16 并批准 → `quantize --export-dir ... --quality-report ... --approval ... --quantizer ...` → 分别比较 F16/Q8、Q8/Q5、Q5/Q4。`compare --stage-pair ... --left ... --right ... --gold-dir ... --export-dir ... --output ...` 输出 T12 原始/最终、按 direct/layered 的质量差值，未审来源支持为 BLOCKED；阶段报告不会自动选赢家。
- 真实 preflight 在模型加载前核 T02 0.6B revision 与权重/config/tokenizer/template SHA、EOS 与 special tokens、T15 完整真实试点 adapter 文件 SHA 和 train/validation 资格、T10 冻结 Gold、T16 最终矩阵/assessment/validation freeze、人工导出选择签收与质量门槛、固定 llama.cpp commit/脚本/quantizer SHA、模型许可证文件。T16 当前仍 BLOCKED，因而实际 `merge` 不会越过前置。审核身份真实性仍由外部流程负责；程序只核记录和本地内容一致性。
- 合并使用固定本地 `AutoModelForCausalLM` + `PeftModel.merge_and_unload(safe_merge=True)`，只载本地文件；转换复用 T02 固定 llama.cpp `convert_hf_to_gguf.py --outtype f16`；量化依次 Q8_0/Q5_K_M/Q4_K_M，命令用 argv、超时、离线环境，产物保存 SHA、字节数、量化类型和 F16 来源 SHA。当前不使用校准数据或 imatrix，manifest 明记 `calibration:null`；若以后使用，必须独立绑定仅训练集来源。保存 tokenizer config、tokenizer.json、chat template hash、EOS/special token 值和许可证依据。
- T17-QA-001：preflight 加入 `final_spec`，在加载模型前由 T16 `compare` 从四组原始报告及 Gold 重算矩阵，再由 `assess_final` 重算决策；单臂/自报矩阵不能满足。现有 T16 外部目标证明尚未闭合，真实选择仍会被挡住。
- T17-QA-002：每条路线单独导出其 T15 adapter，merge 保存 adapter 快照；`run-stage` 读取冻结 Gold、固定解码与 T16 非 RAG 基线 prompt/tokenizer，实际运行本地 PEFT/merged HF 或自行启动固定 SHA 的 loopback llama-server 并使用 `/completion` 的非思考模板文本。即使 T16 选择 RAG，格式回归仍使用相同适配器的固定非 RAG 输入以隔离量化影响；部署 RAG 效果须另验。`run-stage --stage adapter|merged|f16|q8_0|q5_k_m|q4_k_m --database ... --gold-dir ... --export-dir ... --model-dir ... --environment ... --baseline-config ... --output-root ... --version ... [--server ...]` 生成逐样本及 manifest；缺 Gold 300 或模型/产物哈希不符先拒。注入 Toy runner 只记 `SIMULATED`，不能进入比较/批准。`review-template --stage-dir ... --output ...` 产生 `UNREVIEWED_TEMPLATE`，外部真人须逐条填来源支持，再以 `compare --left-reviews ... --right-reviews ...` 校验。比较报告保存 stage/review/Gold 路径；`_approval` 批准前重新读取运行文件、逐行 Gold 与审核记录并重算报告，单独伪造聚合 JSON 不会通过。
- T17-QA-003：转换调用前重验合并权重和 config/tokenizer 文件 SHA，避免审核后文件变化仍被转换。量化输入原有 F16 SHA 检查保持。
- T17-QA-004：GGUF `/completion` 返回的 `prompt` 必须与本地非思考 chat template 生成的请求字符串逐字符相同；不一致按 `inference_failed` 保留在该 Gold 案例分母，不计正常模型答案。分阶段审核重载固定 tokenizer 文件、重放对应 request/source/route，逐行核本地请求 SHA、服务端返回 SHA 与 token 长度，重新计算行文件哈希仍无法掩盖不同 prompt。固定 llama.cpp 原始响应 `prompt` 是处理后字符串；Qwen3-0.6B 锁定 tokenizer `add_bos_token=false`。MAIN 的既存原模型四档本地工程请求已实测请求/响应逐字符相同；该证据只证明协议字段行为，不替代训练后 T17 的真实质量运行。
- 验证：`PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/pytest -q finetuning/tests/test_t17_export.py finetuning/tests/test_t17_regression.py finetuning/tests/test_t17_stage_run.py`；Ruff 0.14.5 检查新增源码/测试。自编/格式与 Toy 控制流不算真实质量证据。真实 T15 训练、T16 选型、完整 Gold、真实合并、F16/Q8/Q5/Q4 阶段运行、CPU 质量比较及真人来源审核均 **NOT RUN**。T02 基础模型工程兼容不代表 T17 训练后候选。

### 原模型工程验证

- 提交 `4b0fc08` 记录了锁定版本 Qwen3-0.6B 的 F16 转换及 Q8_0、Q5_K_M、Q4_K_M 量化。产物位于 `finetuning/artifacts/t17-base-engineering/`。
- 四档均能在 CPU 加载并生成。F16、Q8_0、Q5_K_M 通过单样本严格 JSON 检查。Q4_K_M 输出了带 Markdown 围栏的 JSON，批次退出码为 1。[工程报告](../../../finetuning/reports/t17-base-gguf-engineering.json)
- 待 T15 提供训练产物及 T16 冻结候选后，执行 LoRA 合并前后、转换前后和各量化版本的质量回归。T17 验收待执行。

- DEV 分支首版 `03ee682` 已提交独立 QA，DEV 定向 7 项通过。QA 工程记录 `930cc8b` 核对了文件哈希、大小和原始响应。[核验报告](../../../finetuning/reports/qa/t17-preparation.md)

- 首轮独立 QA `bf739c5` 记录 7 项通过、3 项严格预期失败。T17-QA-001～003 修复中，阶段评测生产入口仍待实现。[首验报告](../../../finetuning/reports/qa/t17-03ee682-initial.md)

- 修复版本 `b6ba87a` 在 DEV 分支加入 `run-stage` 和 `review-template`，按路线绑定产物，转换前核对权重哈希，并从快照重算评测证据。DEV 定向 11 项通过，三项 P1 正在独立复测。

- 独立复测 `18d1e4d` 关闭 T17-QA-001～003，共 18 项通过、1 项严格预期失败。新增 T17-QA-004，GGUF 服务响应回显的提示词与本地渲染不同时仍可进入比较，修复中。[复测报告](../../../finetuning/reports/qa/t17-b6ba87a-retest.md)

- T17-QA-004 工程复核使用锁定 tokenizer 生成含中文和聊天模板标记的提示词，本机固定版本 llama-server 加载原模型 Q5_K_M。发送与回显逐字符相同，SHA-256 为 `9f42a6d7f639a9dd51441702784e84d803722b6aeefa70d949f9127e96674f23`，服务报告 42 个提示词 token。本样本生成含 Markdown 围栏的 JSON，严格 JSON 检查失败，命令退出码 1。本地响应与摘要位于 `finetuning/artifacts/t17-base-engineering/echo-unicode-q5/`。该工程样本尚未运行修复版阶段评测。

- T17-QA-004 修复 `8ce29ae` 经独立复测 `2a8d931` 关闭，T17 定向 22 项通过。[独立复测报告](../../../finetuning/reports/qa/t17-8ce29ae-qa004-retest.md)

- 主分支首次全树回归遇到 QA 夹具导入顺序问题。独立修复 `f6d0b5c` 后，QA 单文件 9 项通过，全树收集 673 项。[收集修复验证](../../../finetuning/reports/qa/t17-qa-fixture-import-retest.md)

- 主分支集成回归 663 项通过、退出码 0。T15 的 2,000 行预检使用此前独立批次，T23 依赖临时 0.8B 模型和重放的两项未纳入。本地收据 `finetuning/artifacts/qa-t17-integration.xml`。

### 2026-12-23 App 0.6B 工程合并验证

DEV 1d715ad 初版仅复用历史合并预测，QA 要求重新生成。23291d8 修复 T17-QA-RELOAD-001，集成 819aafc、4d6d835。独立与主仓各 18 项通过。主仓 GPU 实测命令如下，复跑使用新目录。

```bash
PYTHONPATH=backend:finetuning/src OMP_NUM_THREADS=2 finetuning/.venv/bin/python finetuning/scripts/compare_app_merge.py --data finetuning/data/app-2k-v1/pack-v1 --training finetuning/artifacts/app-2k-v1 --evaluation finetuning/artifacts/app-2k-eval-v1 --output finetuning/artifacts/app-2k-merge-v1
```

[汇总和哈希](../../../finetuning/reports/app-2k-merge-v1.json)。merged-hf 重载 311 个权重张量完全一致。未合并与重载各生成 16 条，3 条文本改变，逐条 assess 结果均一致，解析 14、排程 13。重载预测与历史合并文本 16 条一致。Transformers 提示 Mistral 正则兼容风险，未修改锁定分词器。两套 load_pinned_tokenizer 对 2016 条完整消息逐条执行 mask_assistant_answer，结果完全一致，未验证其他输入。仅限本地工程，正式转换仍待 T16 冻结与阶段批准。

2026-12-24 0.8B 工程实验 c9a4589、41c496a、823ac4b、64ace22、d75da18。独立副本 d244940 定向 13 项通过，另有合成报告和新增案例测试。48 条合并前后 44 条文本相同，均解析 47 条，动作 298/322。已导出 F16、Q8_0、Q5_K_M、Q4_K_M，双线程 CPU 实测中。可复现命令见 finetuning/evaluation/app-independent-v1/README.md，非正式 Gold。

2026-12-24 T17/T18/T23 工程对照完成。d75da18 四档 192 次完整生成及 96 次限长并发探针，QA 656dbcc 独立重算主报告一致。首轮根环境缺 Torch，25 通过、3 失败，切分到微调与后端各自环境后 22+6 项通过。全组 F16/Q8/Q5/Q4 动作覆盖 91.61%、85.40%、72.36%、85.71%。Q4 独立31为 96.52%，旧16仅 66.09%，T23-APP-Q4-009 开放。详细结果 finetuning/reports/app-gguf-48-v1.md。未签收正式 Gold、目标机容量或上线。
