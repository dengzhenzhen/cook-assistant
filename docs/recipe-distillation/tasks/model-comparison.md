# T23：Qwen3-0.6B 与 Qwen3.5-0.8B 对比评估

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：阶段 1 比较工具与 0.8B 独立文本工程 smoke 已完成；真实 Gold/双模型质量基线仍 `NOT_RUN / BLOCKED`，无优胜模型结论。
- 范围：首版，文字输入；不实现 OCR 或视觉推理。
- 前置任务：[T02](./environment-lock.md)、[T12](./evaluation-harness.md)。
- 分阶段依赖：微调对比需要 T11、T15；RAG 对比需要 T14；最终部署决策需要 T16、T17、T18、T19。
- 执行前填写：负责人、目标 CPU、训练 GPU、预算、版本及验证命令。

## 任务描述

在同一菜谱文字识别任务中，对比 Qwen3-0.6B 和 Qwen3.5-0.8B 的基础能力、蒸馏收益、工程兼容性及 CPU 部署成本。判断 0.8B 的质量收益是否值得额外资源，并保留严格 0.6B 需求下的独立达标结论。

本任务先做原模型基线以指导后续训练，再随训练、量化和压测补齐最终结论；不要求等待全部实验完成才开始。现有任务编号不调整，T23 不是 OCR 任务。

## 实现方案细节

### 1. 固定候选与公平比较条件

1. 分别锁定官方模型 revision、tokenizer、聊天模板、文本推理方式及许可证信息。验证实际关闭思考或选择非思考路径的方法，不能把某代模型的参数直接套给另一代。
2. 使用同一金标准、切分、用户原文、字段契约、规则转换器、指标程序和检索片段。模型需要不同系统包装时单独记录，保持任务语义一致。
3. 以同一原文记录比较，保存各自输入/输出 token 数；不同 tokenizer 的等 token 上限不等于等文字覆盖。确保两者都容纳同一输入且答案不被截断，超长请求另设分桶。
4. 先在共同支持的推理路径比较质量，再在各自可部署的 CPU 后端比较实际性能；后端或量化格式无法一致时列明差异，不把差异全部归因于参数规模。

### 2. 原模型基线

1. 复用 T12，在冻结金标准上运行两个原模型；分别评测直接输出 Recipe 和精简抽取转 Recipe 两条路线。
2. 报告 JSON/Schema 合法率、食材 F1、明示数字单位准确率、无依据新增、资料不足识别、关键依赖错误、自动通过及回退率。
3. 单列泡发、连续热锅、同名异做法、文字噪声和缺信息等切片；记录逐样本配对胜负与共同失败原因。
4. 先跑小样本兼容性与长度检查，再完成全量基线；记录重复运行的稳定性，不能只挑选最好的一次结果。

### 3. 同数据蒸馏与 RAG 对比

1. 在同一首轮 2,000 条训练样本、验证集和教师标签上为两个模型分别训练；训练前确认 Qwen3.5 的实际可训练模块、文本输入路径和 LoRA/导出支持。
2. 为每个模型配置相同的试验次数和 GPU 小时上限。允许在各自架构上选择适当 LoRA 模块，报告可训练参数量、有效 batch、上下文、学习率、rank、epoch、token 吞吐与费用。
3. 分别报告同数据/同 epoch 结果及实际资源消耗；预算内独立调优的结果另列，不能将某模型更大调参预算所得收益当作公平基线。
4. 每个模型完成原模型、原模型+RAG、微调、微调+RAG 四组矩阵；RAG 索引和评测查询保持一致。配置选择只用验证集，最终候选冻结后才用于发布测试。

### 4. 量化、CPU 与成本比较

1. 按 T17 分别验证合并、GGUF 转换及量化兼容性；比较共同支持的精度档位，并列出每个模型满足质量门槛的最小部署产物。
2. 在 T18 的同一目标 CPU、线程、上下文覆盖及并发下测试；视觉相关组件不加载，权重和其他实际所需组件分别计入磁盘及内存占用。
3. 记录冷/热启动、首 token、总延迟 P50/P95、实际输出长度、吞吐、峰值 RSS、模型文件大小和超时率。主要长度桶至少 30 次。
4. 结合 T19 比较每有效样本训练成本、每自动成功请求成本及回退费用。量化退化相对各自高精度版本计算，不能只横比量化后总分。

### 5. 决策规则

- 先检查预登记的质量、延迟和内存硬门槛，再比较收益；不得用质量提升抵消超出部署硬预算。
- 若需求严格限定 0.6B，只能以 Qwen3-0.6B 是否达标作交付结论；0.8B 用作能力上界与瓶颈诊断，不宣称为 0.6B 模型。
- 若允许 0.8B，在满足相同门槛的候选间展示质量、延迟、内存和成本的取舍；明确额外质量收益主要出现在哪些输入上。
- 如果两者都不达标，给出缩小任务、修正标签或保留教师回退的建议；不默认更大模型胜出。
- 某架构不能完成本地导出或 CPU 加载时，记录为工程阻塞，不填入推测性能。

## 交付物

- 两模型版本、模板、训练配置与推理兼容性矩阵。
- 原模型与微调/RAG 四组对比报告、逐样本输出及错误切片。
- 量化精度、目标 CPU 延迟/内存及实测成本表。
- 严格 0.6B 交付结论与允许 0.8B 时的选型建议。

## 验收准则

- [ ] 两个候选使用相同冻结数据和指标；模型特有配置与不可比项已披露。
- [ ] 原模型基线在 T15 的训练扩展决策前完成，形成有证据的训练优先级建议。
- [ ] 训练对比包含相同数据、同 epoch 及预算上限记录，未对测试集调参。
- [ ] 两个模型的四组矩阵齐全；无法完成的实验标记阻塞原因，不能标为通过。
- [ ] 导出、量化和 CPU 测试有实际产物与原始记录，主要长度桶不少于 30 次。
- [ ] 质量报告同时给出自动通过率、回退率和关键依赖错误，性能报告含输入输出长度。
- [ ] 按预登记硬门槛形成最终选型，明确 0.8B 不等同于 0.6B。
- [ ] 结论由主任务整合到 T16、T18、T19 及 T20 的部署选择中，未完成最终对比时不宣称选型已验证。

## 完成记录

- 2026-11-20 T23-NATIVE-QA-001：本地 native 推理现在按 `BaselineConfig.timeout_seconds` 设置**每病例完整 tokenization+generation+decode** 期限。实际 CPU 路径在 POSIX fork 子进程运行每病例，超时杀死并回收子进程，逐病例记 `timeout`、保留评测分母；worker 异常记 `inference_failed`。父进程先排空 IPC 结果再等 worker 退出，Toy 大于 pipe 容量回复不会被误记超时。比较清单要求该超时策略，允许真实超时行没有完成的输入 token 哈希。注入 Toy 模型的直接测试使用主线程 POSIX 定时信号，可中断 `sleep`，恢复旧 handler/timer，并拒绝已有活动定时器；它不证明 C/CUDA 内核可被信号中断。生产路径仅支持本地 CPU 的 POSIX fork，父进程预设单 Torch CPU 线程；模型载入本身在 Gold 门槛之后、病例计时之前。固定 0.6B（Transformers 4.57.3）与 0.8B（独立 5.3.0）均实际完成两次连续自编两 token 生成、强制超时、超时后的再次成功生成，原始[0.6B 记录](../../../finetuning/reports/t23-native-timeout-qwen3-0.6b.json)与[0.8B 记录](../../../finetuning/reports/t23-native-timeout-qwen3.5-0.8b.json)绑定同一 runner SHA。此为工程调用验证，不是目标 CPU 性能或 Gold 质量；非 POSIX 与多线程/GPU 路径未验证，真实 Gold=0，未运行真实基线。

- 2026-11-20 T23 MAIN-003：此前 0.8B 的原生工程 smoke 只验证本地 `Qwen3_5ForCausalLM` 文本生成，未验证 T12 通用 HTTP 服务端模板。新增 T23 本地 native baseline 入口：Gold 和来源数据库先由 T12 读验，之后才加载已锁权重；0.6B 实际编码显式传 `enable_thinking=False`，0.8B 使用已实测的 Qwen3.5 默认文本模板，不传 Qwen3 专属开关；两者都用确定性 `do_sample=False`。每次输出绑定真实执行的消息 SHA、输入 token ID SHA、token 数、模板策略、backend/模型/profile/版本及响应长度停止原因。比较入口逐行用固定 tokenizer 重算这些证据，拒绝没有 native 执行证明的通用 HTTP 基线（`NOT_VERIFIED`）；本地只算 prompt 长度不再充当执行证据。工程兼容 smoke 仍不等于 Gold 基线。命令：`PYTHONPATH=backend:finetuning/src <对应固定环境>/bin/python finetuning/scripts/run_t23_native_baseline.py --database <T03 DB> --gold-dir <冻结Gold> --config <对应T12基线配置> --profile <对应T23 profile> --model-dir <已锁本地权重> --output-root <目录> --version <不可覆盖版本>`。`endpoint` 仍是现存 T12 配置的 loopback 字段，native 入口不发 HTTP。真实 Gold=0，未执行任何质量基线。

- 2026-11-20 T23-QA-001/002 修复：规则指纹现在纳入 T12 实际使用的 T11 提示正文、菜名规范化所在 `split_pack.py`、T09 调度引擎实现；三个临时改动各触发新指纹，纯文档变更仍不触发。配对逐样本保留 provider `finish_reason`，`length` 标为输出截断；聚合分别计已截断、已知未截断和未知，截断病例仍在固定分母中，不作为普通完成答案悄然比较。旧无指纹产物仍需重跑。

- 2026-11-20 0.8B 工程兼容实测：下载前本机磁盘剩余 839 GB、可用内存约 10 GiB；仅下载公开固定 revision `2fc06364715b967f1860aea9cf38778875588b17` 的 1,746,942,600 字节权重与 tokenizer/config/许可，不下载 27B 或视觉预处理组件。官方 [Transformers 5.3.0 Qwen3.5 文档](https://huggingface.co/docs/transformers/v5.3.0/model_doc/qwen3_5) 存在 `Qwen3_5ForCausalLM` 与 `Qwen3_5TextConfig`；独立 `finetuning/comparison/uv.lock` 固定 Transformers 5.3.0、Torch 2.5.1、tokenizers 0.22.2 等，不修改 T02 4.57.3 环境。固定 checkpoint 的 config、Apache-2.0 LICENSE、tokenizer_config、chat_template 和权重 SHA 全核对；`text_config` 构造的原生 `Qwen3_5ForCausalLM` 加载 752,393,024 参数，missing/unexpected 权重键均 0，`visual` 组件不存在。纯文本默认模板含**空** `<think>...</think>` 前缀，生成 2 token `好。`，无思考正文；本次 CPU 工程 smoke 27.846 秒，峰值 RSS 5,222,416 KiB，只证明本机兼容，不是目标 CPU 性能、Gold 质量或通用非思考保证。初次两次脚本适配分别因 loading_info 返回 set、Transformers 5.3 BatchEncoding 而失败；修正后第三次生成通过，原始成功结果保留在[工程 smoke JSON](../../../finetuning/reports/t23-engineering-smoke.json)。

```sh
UV_CACHE_DIR=/tmp/recipe-distillation-t23-uv-cache uv lock --project finetuning/comparison --check --offline
UV_CACHE_DIR=/tmp/recipe-distillation-t23-uv-cache uv sync --project finetuning/comparison --locked
finetuning/comparison/.venv/bin/python finetuning/comparison/smoke_qwen35_text.py --model-dir /tmp/recipe-distillation-t23-model --output /tmp/t23-new-smoke.json
```

  实际 smoke 使用相同锁定直接依赖安装在 `/tmp/recipe-distillation-t23-venv`；上面的 `uv sync` 是独立环境重建命令，未将安装内容提交仓库。模型目录为可逆的 `/tmp` 下载，可用 `huggingface_hub.snapshot_download` 固定 `revision='2fc06364715b967f1860aea9cf38778875588b17'`、`local_dir='/tmp/recipe-distillation-t23-model'` 与 `allow_patterns=['LICENSE','README.md','config.json','chat_template.jinja','merges.txt','model.safetensors-00001-of-00001.safetensors','model.safetensors.index.json','tokenizer.json','tokenizer_config.json','vocab.json']` 重建；smoke 再逐文件核 SHA。未安装 `flash-linear-attention`/`causal-conv1d`，本次自动退回 Torch 路径。固定 tokenizer 在相同自编 T11 direct 消息上测得 0.6B 与 0.8B 均为 1,923 token，此单例不是 Gold 长度覆盖率。

- 2026-11-20 同指标程序门槛：T12/T14 新逐样本与 manifest 记录 `t12-rule-fingerprint-1`，对评测/来源审核/转换/语义规则及 backend Recipe/数量/调度模型源文件和 Pydantic/OR-Tools 版本做内容 SHA；T12 来源审核记录绑定该指纹。T23 比较时两个基线必须彼此相同且等于当前规则实现，否则拒绝并要求用同一实现重评分或重跑。旧 `t12-1.0` 仅有版本字符串的产物缺指纹，不能当作同规则基线；不以整个 Git HEAD 作为规则版本，文档提交不使结果失效。

- 负责人 / 日期：DEV / 2026-11-20；只做阶段 1 工具。模型卡与固定 revision 核查日期 2026-11-20。
- 数据、模型、后端与配置版本：0.6B 复用 T02 已锁 `c1899de289a04d12100db370d81485cdf75e47ca` 和固定 tokenizer/template SHA；官方 [Qwen3-0.6B 卡](https://huggingface.co/Qwen/Qwen3-0.6B) 声明 Apache-2.0，明确 `enable_thinking=False` 非思考模板。0.8B 复用 T02 已登记 `2fc06364715b967f1860aea9cf38778875588b17`；官方 [Qwen3.5-0.8B 卡](https://huggingface.co/Qwen/Qwen3.5-0.8B) 声明 Apache-2.0、文本任务默认非思考；该 revision 的[配置](https://huggingface.co/Qwen/Qwen3.5-0.8B/blob/2fc06364715b967f1860aea9cf38778875588b17/config.json) 是 `Qwen3_5ForConditionalGeneration`/`qwen3_5`，本次以其 `text_config` 和独立 Transformers 5.3.0 原生文本类验证，未复用 0.6B 模型加载类或模板开关。
- 基线结果与阶段决策：`t23-base-1.0` 消费 T10 冻结 Gold 与两个 T12 `request_only_base` 清单，核文件 SHA/计数、同 Gold 身份/顺序/用户原文、相同 seed/temperature/输出上限；T12 现有两路线指标、每 case 输出错误及 token/延迟均保持。按各自 tokenizer 计算 prompt 长度并报告共同可容纳与单边/双边超长桶；两个 baseline 的 source-support 人审记录必须完整。原模型双基线、重复运行、真实来源审核均 0，所以不生成质量报告或胜者，严格 0.6B 交付结论单列待预登记门槛。
- 微调、量化及 CPU 验证命令与结果：阶段 2～4 均 `NOT_RUN`；T15 真实训练与 T17/T18/T19 前置均阻断。`PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-t23-venv/bin/python -m pytest -q finetuning/tests/test_model_comparison.py` → 3 passed（自编配对/同请求不同来源身份、长度桶、错误 smoke 拒绝）；根环境全开发测试 223 passed、2 skipped（根环境无训练依赖）；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests finetuning/comparison` → All checks passed；`uv lock --project finetuning/comparison --check --offline`、独立环境 `uv pip check` 均通过。缺 Gold CLI → exit 2 `T10 frozen gold manifest is absent` 且无产物。
- 产物链接与最终选型：[比较模块](../../../finetuning/src/recipe_distillation/model_comparison.py)、[非交互入口](../../../finetuning/scripts/compare_models.py)、[0.6B 配置](../../../finetuning/configs/t23-qwen3-0.6b-profile.json)、[0.8B 已验证文本配置](../../../finetuning/configs/t23-qwen3.5-0.8b-profile.json)、[独立环境锁](../../../finetuning/comparison/uv.lock)、[工程 smoke 脚本](../../../finetuning/comparison/smoke_qwen35_text.py)、[独立基线配置](../../../finetuning/configs/t23-qwen3.5-0.8b-baseline.json)。最终选型无。
- 已知限制与后续动作：当前 Gold 0、两模型原模型真实基线 0。工程 smoke 在开发 CPU 用 2 token 自编提示，不能说明菜谱质量、长上下文、服务稳定性或目标 CPU 预算。比较工具不根据参数规模猜测胜者，不将长度不同造成的不可比项解释为质量差异。待 T10/T12 真实 Gold 与两模型同源基线后再做 paired analysis；后续训练、RAG、量化/CPU、成本阶段仍未运行。

## 最新执行状态（2026-11-20）

- DEV阶段1提交：1433b7e、57ed4f0、3ba163a、6b19433、b198b68、fb3e6be已按顺序集成；MAIN业务2a72ebc、独立测试9fb053e。业务文件与DEV指定版本字节一致，任务文档保留双方历史说明。
- QA 9c12419独立核对0.8B固定工件、独立环境与原生text-only两token CPU工程smoke；不等于CPU发布压测、质量评估或两模型Gold基线。
- QA bb05388：指纹/截断旧缺口关闭，相关18 passed；实际0.6B tokenizer到Toy generate输入一致1 passed；0.8B工件/独立smoke回放3 passed；新增原生推理未执行timeout_seconds为P1 OPEN，1 strict xfail。
- QA b78009c关闭T23-NATIVE-QA-001：18 passed、Ruff通过；200k回复管道、kill/reap后恢复、无fork拒绝、策略绑定通过，两模型各四阶段短工程smoke退出码0。报告：[原生超时复测](../../../finetuning/reports/qa/t23-native-timeout-fixed-fb3e6be.md)。此前bb05388新增缺口属于历史，现已局部关闭。MAIN 9fb053e回归中，后端在受审环境102项通过，微调577项通过、2项失败（exit 1）。两个T12用例分别涉及推理注入接口和来源审计清单规则指纹。修复集成后，f887555微调全量复测579项通过，退出码0。
- 真实Gold、人审来源支持标签、两个原模型配对质量基线均0/NOT_RUN；微调、量化、目标CPU及成本比较待各自前置，未作胜出或扩展决策。

- 2026-12-01 本机恢复检查：先前独立 0.8B 模型目录和 QA 重放文件均缺失，现有 0.6B 目录仍在。使用独立临时缓存运行 `uv lock --project finetuning/comparison --check --offline` 通过。以该缓存重建时缺 Transformers 5.3.0 wheel，默认沙箱也无法解析固定模型下载域名，因此本轮未重跑 0.8B 工程测试。真实 Gold 质量基线仍未运行，前次固定工程收据保留。

- 2026-12-01 恢复进展：授权执行环境已下载并匹配固定 0.8B 配置、许可证、tokenizer 配置和聊天模板哈希。锁定 0.8B 本地 tokenizer 空思考块用例 1 项通过，收据 `finetuning/artifacts/qa-t23-restored-tokenizer.xml`。权重及独立运行环境仍在恢复，未完成模型推理重放。
- 独立阶段审计 `dfdc29f` 确认现有 T15/T16/T17 的生产路径只覆盖 0.6B，T18 目标门依赖这条导出链。真实阶段 2–4 尚未执行，DEV 正实现独立 0.8B 训练兼容。[独立阶段审计](../../../finetuning/reports/qa/t23-stages2-4-readonly-audit.md)

- 2026-12-01 固定 0.8B 权重恢复：分片 1,746,942,600 字节，SHA-256 `04b1c301231dd422b8860db31311ab2721511346a32cb1e079c4c4e5f1fe4696`。固定 llama.cpp `ad9d9e8f50e6ff9a6bfbbdd3aef6d74a8428cf4e` 转换原始 checkpoint 的 GGUF 词表及 BF16 权重均成功；BF16 产物包含 299 张量，SHA-256 `db41f57f056320bc390345500f8f2d6c8562ffd620847b6a242bc10a61c56989`。使用同版本 `llama-server` 本机 CPU、2 线程、512 上下文、temperature 0 和 seed 20261119，向 `/completion` 发送含空思考块的中文单例提示，实际生成「好」（2 个生成 token）。此项仅覆盖原始权重转换及本机推理兼容，正式 Gold 质量、量化保真度和目标 CPU 性能均未运行。
- 2026-12-01 原始 0.8B 量化工程检查：同一固定 llama.cpp 的 `llama-quantize` 将上述 BF16 转为 Q4_K_M，退出码 0。产物 547,308,096 字节（BF16 为 1,557,660,224 字节），SHA-256 `5c15398fbf1c56992ae93c758c893c1b508507046be277efa7fccdb51484aa6e`。同一台开发 CPU、相同提示和生成设置下，BF16 与 Q4_K_M 的单例均返回「好」（各 2 token）。微调后量化、Gold 配对保真度及目标 CPU 测试仍为 NOT_RUN。
- 2026-12-01 原比较环境按锁安装 63 个包（Transformers 5.3.0、Torch 2.5.1+cu124）。固定权重的 CPU 原生重放生成「好。」（2 token），加载 320 个文本权重张量，752,393,024 参数，缺失/意外权重键均为 0，视觉组件未加载。工程回归 `finetuning/tests/qa/test_t23_engineering.py` 3 项通过。本机收据为 `finetuning/artifacts/t23-recovery/smoke.json`。此环境和测试覆盖原始模型推理，T23 新训练依赖锁及 adapter 路径待单独验证。

- 2026-12-01 阶段 2 工具准备：新增独立 0.8B 文本训练入口。该入口先复用 T15 的真实 Gold、T11 同源双路线 2,000 条、T12 冻结基线、T01 预算与断点门槛，再核 T23 双模型基线及独立冻结等额试验预算；任何缺口均在加载模型和 optimizer 前拒绝。使用固定 Qwen3.5 文本类、默认非思考模板的实际前缀/答案/EOS 掩码和文本专用 LoRA 模块。独立 comparison 锁增加 `datasets==5.0.1`、`peft==0.18.0`、`trl==0.27.0`，保留 Transformers 5.3.0/Torch 2.5.1；T02 的 0.6B 锁不变。固定 0.8B 权重 SHA、索引 SHA 与 safetensors header 核对：488 个张量键与索引精确一致，其中 320 个 `model.language_model`、153 个 `model.visual`、15 个 `mtp`。Transformers 5.3 的 `qwen3_5_text` 转换将文本前缀映射到文本模型；加载后仍要求文本权重无 missing/unexpected 键且无视觉模块。自编格式及实际固定 tokenizer 的掩码测试通过；**尚未在本轮运行真实 0.8B 优化器训练、adapter 重载或同 Gold 质量基线**，Gold/人审/训练预算仍为 0/未冻结，阶段 2 真实验收 `BLOCKED`。入口 `finetuning/scripts/run_t23_qwen35_pilot.py` 的预算模板默认 `BLOCKED_NOT_FROZEN`，不能直接授权运行。
- T23-STAGE2-QA-001：预算模板 `t23-stage2-budget-2` 增加 `approval_path`。冻结时填写主机上审批文件的绝对规范路径，并在所有试验和恢复中使用同一个受控预算目录。完整 0.8B 试验在相邻 `.t23-trials/` 登记一次，登记绑定输出目录和预检身份，并以文件锁限制并发；恢复须用原输出目录及其 checkpoint。登记后即消耗一次完整试验名额，运行失败时保留登记与累计预算供恢复。多主机须共享同一目录和支持文件锁的文件系统，当前仅本机验证。预算模板仍为未冻结状态，修复 `190858e` 经独立 QA `7a89d8f` 关闭。
- 2026-12-01 文本 LoRA 工程冒烟：调用阶段 2 的**生产文本加载器**读取已核 SHA 的 0.8B checkpoint，并在 CPU 对自编 30-token 消息注入 PEFT LoRA 后完成一次无梯度前向；12 类目标均存在，可训练参数 10,822,656，有限 loss 1.492264747619629，logits 形状 `[1,30,248320]`，进程峰值 RSS 3,824,148 KiB。原始[收据](../../../finetuning/reports/t23-stage2-peft-cpu-smoke.json)与[重放脚本](../../../finetuning/comparison/smoke_qwen35_peft.py)固定权重和依赖版本。此收据在 `uv sync --locked` 建立的独立 comparison 训练环境重放，Transformers 5.3.0、Torch 2.5.1、TRL 0.27、PEFT 0.18。T15/T23 共享运行器及相关定向回归 50 项通过。缺可选 fast kernels 时实际退回 Torch 路径。没有 optimizer、反向传播或参数更新；GPU 显存/吞吐、adapter 保存重载、断点恢复和 Gold 质量均未验证，不能计为 T15 训练冒烟或 T23 同数据训练结果。
- 2026-12-01 追加 adapter 工程检查：锁定训练环境中，生产加载器读取实际 0.8B 权重并注入未训练的 LoRA；保存 adapter 后，以相同权重重新创建基础模型并通过 `PeftModel.from_pretrained` 加载，固定自编样本末位 logits 逐值一致（`rtol=0, atol=0`）。仅验证 CPU 序列化与推理兼容，优化器更新、训练后 adapter 与训练 checkpoint 恢复均未运行。

- 2026-12-01 阶段 2 工程集成 `7ebacc6`：独立 QA `7a89d8f` 关闭预算重复启动缺陷，定向 35 项通过；MAIN 在集成版以两套固定 tokenizer/权重复测，累计 58 项通过。正式双模型质量与训练验收继续为 BLOCKED。
- 2026-12-01 合并兼容工程检查：未训练的 0.8B LoRA 经 `merge_and_unload(safe_merge=True)` 合并后，自编样本的末位 logits 与合并前逐值一致。固定版 llama.cpp 将合并的文本 checkpoint 导出 F16 GGUF，SHA-256 `e53b4f322a6e810fe2ba81e850d8d4ee4e9b557982999c871fee733d2eba76ed`。同一短中文提示的 CPU 加载生成返回「好」（2 token）。此检查使用未训练 adapter 和单例提示，正式 T17 候选导出及 Gold 保真度、T18 目标 CPU 测试均未运行。
- 2026-12-01 集成全量回归：`7ebacc6` 的微调源和测试全套 758 项、后端干净 Git 快照 154 项通过，两条命令退出码 0，JUnit 均无失败、错误或跳过。后端首次默认沙箱运行停在 Starlette TestClient，单用例在受审环境通过后重跑全套。收据 `finetuning/artifacts/t23-recovery/stage2-{full,backend}.xml`。正式 Gold、训练与目标 CPU 继续为 BLOCKED。

- 2026-12-02 已集成双模型四组对照工具。执行入口沿用 T16 验证集决策和冻结 Gold，比较入口核对逐病例和按序检索片段。训练审批 v3 提供同一审批下的两模型 × 两路线预算预留，比较前检查四份训练产物的曲线、权重、重载和账本。独立复测 `e541631` 与 `c5bc794`，MAIN 定向 40 项通过，锁定环境另 10 项全部通过（含实际 Qwen3.5 超预算用例）。真实训练、Gold 四组及目标 CPU/成本仍未运行。

- 2026-12-02 0.8B 导出工具集成，涵盖冻结验证与最终质量预检、adapter 合并、F16 转换、量化及阶段评测。独立 QA `49cdb20` 关闭 QA-001/002，独立与 MAIN 集成定向各 36 项通过。真实 Gold、训练产物、正式导出和目标 CPU 尚未验收。[独立复测](../../../finetuning/reports/qa/t23-export-fixed-3595585.md)

- 2026-12-02 0.8B 目标 CPU 工具集成。验证完整导出质量审批链、冻结硬件预算、原始样本的逐病例/档位/预热/冷暖/并发覆盖，复用现有 T18 计量。独立 QA `f7af60c` 关闭 QA-001/002，独立和 MAIN 定向各 49 项通过。正式量化候选、目标硬件、双模型同机结果及成本仍未运行。[独立复测](../../../finetuning/reports/qa/t23-cpu-fixed-52c0cce-35f3f1c.md)

- 2026-12-02 双模型 CPU/成本对照工具集成。使用 `finetuning/scripts/compare_t23_capacity.py` 重放两套 CPU 报告并绑定同目标设备、workload、服务器二进制、相同路线和四试验共享冻结预算；用 T19 对账区分 GPU 实测时间、租金估算、共享 API 与未知部署现金。独立 QA `d709500` 关闭两项 P1、定向 23 项通过；MAIN 集成定向 66 项通过。真实 Gold、训练、同机 CPU、成本和最终选型仍未运行。[复测报告](../../../finetuning/reports/qa/t23-capacity-fixed-a636488.md)

## 2026-12-15 App 输入预检

78 条 App 回执以固定版本分词器做完整消息和答案掩码预检，4096 token 内两模型共同容纳 67 条，9 条均超限，烤鱼和水煮肉片仅 0.6B 超限。未截断、未训练。0.8B 最长 5592 token。使用本地固定权重目录和比较环境重跑 T23 的模板、权重清单及 RAG 上限测试，5 项通过。长度覆盖率不能用于判断模型质量。本地报告见 `finetuning/data/t08-app-deepseek-initial/paired-mask-preflight-78.json`。

### 2026-12-21 工程包全量长度预检

DEV 3f5a7bb，独立 QA 8 项通过，集成 0fa334f，联合回归 17 项通过。QA 初次缺比较环境及模型链接，补齐固定路径后 DEV、QA、MAIN 逐样本报告相同。两个环境分别使用各自文本模板，逐条按 receipt 和切分配对，未截断。[汇总及明细哈希](../../../finetuning/reports/app-2k-v1-lengths.json)。

| 模型 | 训练总 token | 验证总 token | 最长完整消息 | 最长回答含 EOS |
| --- | ---: | ---: | ---: | ---: |
| Qwen3-0.6B | 3252497 | 24892 | 2525 | 1498 |
| Qwen3.5-0.8B | 3140981 | 24121 | 2456 | 1468 |

两者在 2000+16 条上均通过回答掩码检查，完整消息不超过 4096、参考答案含 EOS 不超过 2048。此批优先短菜谱，不能外推到长文本。未生成预测、训练 0.8B 或判定优胜模型。使用新输出路径复现。

```bash
PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python finetuning/scripts/compare_app_lengths.py --data finetuning/data/app-2k-v1/pack-v1 --output finetuning/data/reviews/t23-length-3f5a7bb.json
```

### 2026-12-21 双原模型工程推理

DEV 8f90d20 集成 425db5f，独立与集成各 2 项通过。固定 0.8B 纯文本模型在本地 RTX 2080 Ti 运行，FP16、每批 4 条、贪心、4096 上下文、最多生成 2048 token。只输入答案前缀前的提示，采用各模型自己的模板与停止符。缺少可选加速库，使用 PyTorch 实现。首批 4 条正常结束，原始预测在 finetuning/artifacts/app-2k-q35-v1。评分开发版 08d85d4 发现 T23-QA-PREFIX-001，待修复复测后集成。

#### 完整结果与复现

16 条生成结束。评分器 08d85d4 和修复 0b1b823 在修复版本独立验证后一起集成至 36f5b7e、8a63bd8。T23-QA-PREFIX-001 已关闭，评分重建 16 条提示词的实际 token 序列，核对整体摘要及每条长度。独立评分测试 8 项，集成联合回归 27 项通过。独立 QA 与主仓报告逐字节一致，另逐条调用 assess 复算一致。[汇总及预测摘要](../../../finetuning/reports/app-2k-q35-v1.json)。

| 同一组 16 条 | 合法 JSON | App 解析 | 菜名匹配 | 默认厨房可排 |
| --- | ---: | ---: | ---: | ---: |
| Qwen3-0.6B 原模型 | 16 | 4 | 14 | 4 |
| Qwen3.5-0.8B 原模型 | 14 | 0 | 13 | 0 |
| Qwen3-0.6B LoRA（另列） | 16 | 14 | 14 | 13 |

两基座共同解析失败 12 条，仅 0.6B 通过 4 条。0.8B 第 5、8 条达到 2048 token 上限，JSON 不完整。其余 14 条正常结束，其中 3 条误判为只有菜名，缺 tasks。11 条完整结构尝试均带多余 name_only=false，其中 8 条 estimated_fields 为对象、2 条列表含对象，均不符合字符串列表要求。未改写输出或放宽 App 规则。只评估短文本工程包，不代表线上正确率，不用于冻结模型。0.8B 尚未同数据微调，正式 Gold、重复稳定性和双路线对照未完成。

以下命令首次运行使用全新目录，断点续生成时追加 --resume，复评分用新输出文件。

```bash
export PYTHONPATH=backend:finetuning/src
D=finetuning/data/app-2k-v1/pack-v1
O=finetuning/artifacts/app-2k-q35-v1
finetuning/comparison/.venv/bin/python finetuning/scripts/evaluate_app_qwen35.py --data "$D" --output "$O"
finetuning/.venv/bin/python finetuning/scripts/score_app_qwen35.py --data "$D" --qwen3 finetuning/artifacts/app-2k-eval-v1 --qwen35 "$O" --output "$O/report.json"
```

2026-12-21 稳定性工具 b394921 集成 195dc4c，独立和主仓各 9 项通过。两轮预测分别存入原目录与 app-2k-q35-repeat-v1、app-2k-eval-repeat-v1，完整性检查通过前不计算稳定性。

两轮本地 GPU 运行完成。按上文生成命令使用新的 app-2k-q35-repeat-v1 目录，0.6B 使用 evaluate_app_sft.py、原训练目录和 app-2k-eval-repeat-v1。两轮均未使用断点或沿用预测。执行以下命令时指定新的输出文件。

```bash
PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python finetuning/scripts/audit_app_stability.py --root finetuning --output finetuning/reports/app-2k-stability-v1.json
```

[重复运行报告](../../../finetuning/reports/app-2k-stability-v1.json)显示三组各 16 对预测文件哈希相同，各项通过判定一致。严格 JSON 对象可比较且相同的条数分别为 0.6B 基座 6、LoRA 16、0.8B 基座 14。另 12 条两次同样不可比较。0.8B 有 2 条截断。0.6B 基座重复 continuous_groups 的为第 3、4、10 条，重复 estimated_fields 的为第 5、6、7、8、11、12、15 条。原 App 解析接受其中第 4 条，若额外要求键唯一，0.6B 基座解析由 4/16 降至 3/16。历史成绩保持原规则，T20 本地服务另查。结果仅限同机、同软件及同批次顺序下的两次贪心生成。

### 2026-12-23 本地 App 工程训练

DEV 21bb75e 集成 ecc2870，独立与集成各 15 项通过。固定同一份 pack-v1、seed 20261120、FP16、rank 16、学习率 0.0001、每 8 条更新一次，强制激活重计算。RTX 2080 Ti 单机运行，预检命令如下。独立检查点工具 73d884b 和按步数结束的策略 ef5a0a2 集成至 27a1098 和 1cc4b98，独立与集成各 30 项通过。

```bash
export PYTHONPATH=backend:finetuning/src OMP_NUM_THREADS=2
P=finetuning/comparison/.venv/bin/python
D=finetuning/data/app-2k-v1/pack-v1
O=finetuning/artifacts/app-2k-train35-v1
$P finetuning/scripts/run_app_sft.py --qwen35 --data "$D" --output "$O" --stop-after 10
$P finetuning/scripts/evaluate_app_qwen35_checkpoint.py --data "$D" --training "$O" --verify-only
$P finetuning/scripts/run_app_sft.py --qwen35 --data "$D" --output "$O" --resume
```

新任务可省略 --stop-after 10 直接完成一轮。原未耗尽账本续训时迁移，保留原始用时和峰值。按 Decision-034 不设置训练时长上限，正式对照仍未验收。

最终评测 DEV d90caaa，集成 ffac7e0。独立 4 项、集成训练及检查点 22 项通过。comparison 环境第 10 步副本 372 个张量通过只读复验，默认环境版本不匹配被拒绝。第 250 步完成后使用上文环境执行下列命令，核对导出适配器并对比同一批 16 条的两套 LoRA。最终权重及生成结果尚未验证。

```bash
$P finetuning/scripts/evaluate_app_qwen35_checkpoint.py --data "$D" --training "$O" --output finetuning/artifacts/app-2k-q35-lora-v1
```

### 2026-12-23 两套 LoRA 工程对照完成

主仓 51c3e78，Qwen3.5 从第 10 步恢复至第 250 步。累计 16446.98 秒，显存峰值 5500245504 字节，可训练参数 10822656，验证损失 0.679497 → 0.299372。固定 372 个张量经检查点、导出和回读核对，内存合并后按相同 16 份验证提示贪心生成。[汇总和原始报告摘要](../../../finetuning/reports/app-2k-lora-pair-v1.json)。

| LoRA | JSON | App 解析 | 菜名 | 默认厨房 |
| --- | ---: | ---: | ---: | ---: |
| Qwen3-0.6B | 16 | 14 | 14 | 13 |
| Qwen3.5-0.8B | 16 | 12 | 15 | 10 |

0.8B 第 5 条任务 ID 重复，第 8、12、14 条资源释放顺序无效，第 3、10 条厨房不可排。两者 10 条共同解析成功，4 条仅 0.6B 成功，2 条仅 0.8B 成功。按原始预测计分，无人工补边。工程链路优先保留 0.6B，未冻结正式候选。短文本样本少，未覆盖正式 Gold、双路线和 RAG，也未执行生产切换。

MAIN 在独立副本 51c3e78 使用 comparison 环境 CPU verify-only 复核最终 372 个张量。QA 按 receipt 复算两组共 32 条预测，与报告逐项一致。0.8B 合并后结果沿用 app-2k-q35-lora-v1/base.jsonl 文件名，0.6B 使用 app-2k-eval-v1/adapter.jsonl。

### 2026-12-23 0.8B 对照扩充包

开发 9874674、642f222，集成 f1f9b86、a575c58。独立测试训练相关 37 项，评估相关 30 项（部分重叠），原 250 步 372 个张量仍能只读验证。真实 3152 条使用 0.8B 固定 tokenizer 和 assistant-only mask 预检，最大 2605 tokens，未溢出。固定与 0.6B 相同的 3136 训练和 16 验证样本、随机种子、4096 上下文、392 步、rank 16、FP16、学习率和生成上限。使用各自原生文本模板及 LoRA 目标。仅比较工程输出；跨分词器损失不作为排名指标。

首次从根目录执行，训练中断时仅给训练命令追加 --resume，评估中断时只恢复评估。所有输出使用独立新目录。

```bash
export PYTHONPATH=backend:finetuning/src OMP_NUM_THREADS=2 COOK_DEEPSEEK_API_KEY='' HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
D=finetuning/data/app-expanded-v1/pack-v1
O=finetuning/artifacts/app-expanded-q35-v1
E=finetuning/artifacts/app-expanded-q35-eval-v1
P=finetuning/comparison/.venv/bin/python
$P finetuning/scripts/run_app_sft.py --qwen35 --expanded-pack --data "$D" --output "$O"
$P finetuning/scripts/evaluate_app_qwen35_checkpoint.py --expanded-pack --data "$D" --training "$O" --output "$E"
.venv/bin/python finetuning/scripts/score_app_action_coverage.py --reference finetuning/configs/app-action-coverage-v1.json --validation "$D/validation.jsonl" --predictions "$E/base.jsonl" --output "$E/coverage.json"
.venv/bin/python finetuning/scripts/replay_app_schedule.py --validation "$D/validation.jsonl" --predictions "$E/base.jsonl" --output "$E/schedule.json"
```

2026-12-24 T23 扩充包 0.8B 完成 392 步，累计约 33607 秒，显存峰值 5.78 GB。独立 642f222 验证 372 个张量，完整率与排程复算一致。相同 3136+16 数据上，0.6B → 0.8B 解析 12 → 16，动作 75 → 109（共 115），整菜 9 → 10，默认排程 10 → 13。详见 finetuning/reports/app-expanded-q35-pair-v1.json。仅工程对照，未完成目标 CPU 验收。

预测文件沿用 base.jsonl 文件名，实际来自第 392 步适配器合并后的文本模型。核验以 binding.json、适配器摘要和报告为准。第 1、3、12 行默认缺蒸锅，临时仅将 steamer 改为 1 后这三条均通过任务集合和依赖时间检查，默认配置未改动。

固定动作规则未命中第 1、3、6、9、14、15 行各一项。第 1 行“混合温水”、第 9 行“小火煎”、第 15 行“中火煮制”有表达或省略主语导致的匹配局限，保持原评分不改。第 14 行切肉、腌制、炒制、合拌依赖正确，切葱花缺失且黄瓜被错误列为必需，记录 T23-APP-NEGATION-008。评测不等价于人工逐项验收。

### 2026-12-24 RTX 2080 Ti 加速兼容性

SM 7.5、CUDA 12.4、Python 3.10.12、torch 2.5.1+cu124、Triton 3.1.0、Transformers 5.3.0。只在临时 PYTHONPATH 目录使用 fla-core 和 flash-linear-attention 0.3.2、einops 0.8.2、setuptools 75.8.0、官方 causal-conv1d 1.5.0.post8（cu12torch2.5、ABI FALSE、cp310、Linux x86_64）。原环境未安装这些加速库。独立卷积和 Gated Delta Rule 前反向结果有限，Transformers 快速路径实际启用。

同一扩充训练首行（1722 输入 token），原生 0.8B FP16、rank 16、激活重计算、LoRA 初始化种子 20261120、每次前向种子 123，损失乘 16 反向，无优化器更新。两路径串行各跑三次，剔除首次。原版 10.928、10.570 秒，快速版 1.196、1.194 秒，均值比约 9.0。损失分别 0.58105659 和 0.58105677，缩放梯度范数 36.4431 和 36.4332。初次编译耗时数分钟，旧版 FLA 提示推荐 Python 3.11 和 Triton 3.2。仅单样本工程检查，不证明完整训练、推理、数值等价或长期稳定。未改变既有权重或正式环境。

### 2026-12-24 在 0.8B 专用环境默认启用 GPU 加速

Linux x86_64、CPython 3.10、Torch 2.5.1+cu124、C++11 ABI FALSE。comparison 锁定 flash-linear-attention 和 fla-core 0.3.2、causal-conv1d 1.5.0.post8 的官方 CUDA wheel。原 82 个包版本不变，新增 9 个包，uv lock --check 与 uv pip check 通过。仓库根目录重建及检查如下。

```bash
uv sync --project finetuning/comparison --locked
finetuning/comparison/.venv/bin/python -c 'from transformers.models.qwen3_5 import modeling_qwen3_5 as q; assert q.is_fast_path_available'
```

仅在可见 CUDA 的环境检查快速路径。CPU --verify-only 主动隐藏 GPU，提示回退属预期。Triton 3.1、Python 3.10 低于 FLA 推荐版本。需要原实现做对照时，可使用独立目录恢复启用前的环境，避免更换现有训练环境。

```bash
old=$(mktemp -d)
git show 35d102d:finetuning/comparison/pyproject.toml > "$old/pyproject.toml"
git show 35d102d:finetuning/comparison/uv.lock > "$old/uv.lock"
uv sync --project "$old" --locked
```

[10 步实测](../../../finetuning/reports/app-q35-fast-smoke-v1.json)使用上述扩充训练命令，输出改为 finetuning/artifacts/app-expanded-q35-fast-smoke-v1 并追加 --stop-after 10。与历史训练前 10 步绑定及逐步 token 数一致。步耗时中位数 91.73 → 26.89 秒，含首步编译的 10 步耗时之和 913.15 → 647.39 秒，不含进程启动和初始评估。第 10 步 loss 0.369412 → 0.369314，梯度有限，检查点只读复验 372 个张量。未覆盖完整 392 步加速重训或生成质量。独立 QA 工具回归 58 项通过、2 项跳过。

2026-12-24 0.8B 工程实验 c9a4589、41c496a、823ac4b、64ace22、d75da18。独立副本 d244940 定向 13 项通过，另有合成报告和新增案例测试。48 条合并前后 44 条文本相同，均解析 47 条，动作 298/322。已导出 F16、Q8_0、Q5_K_M、Q4_K_M，双线程 CPU 实测中。可复现命令见 finetuning/evaluation/app-independent-v1/README.md，非正式 Gold。

2026-12-24 T17/T18/T23 工程对照完成。d75da18 四档 192 次完整生成及 96 次限长并发探针，QA 656dbcc 独立重算主报告一致。首轮根环境缺 Torch，25 通过、3 失败，切分到微调与后端各自环境后 22+6 项通过。全组 F16/Q8/Q5/Q4 动作覆盖 91.61%、85.40%、72.36%、85.71%。Q4 独立31为 96.52%，旧16仅 66.09%，T23-APP-Q4-009 开放。详细结果 finetuning/reports/app-gguf-48-v1.md。未签收正式 Gold、目标机容量或上线。
