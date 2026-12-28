# T15：首轮 LoRA 蒸馏训练

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：离线预检、掩码和训练配置工具阶段；真实训练 `NOT_RUN / BLOCKED`。
- 范围：首版。
- 前置任务：[T02](./environment-lock.md)、[T11](./split-augment.md)、[T12](./evaluation-harness.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## App DeepSeek 替代训练入口

T15 现有预检固定校验 T11 的结构化请求提示词和答案 Schema。App 替代数据需有独立的训练协议标识，绑定 App 的系统提示词、实际请求文本、答案校验代码指纹、来源版本和分组切分清单。预检应按协议逐条匹配消息和答案，复用已有 tokenizer、assistant-only 掩码、预算及断点恢复。切分隔离和基线证据仍需通过原有关卡。真实样本首批验证与模型训练状态待记录。

## 任务描述

用 2,000 条高质量训练样本验证微调收益，限制试验规模。

## 实现方案细节

1. 使用 TRL/PEFT，非思考模板；先用极小样本训练冒烟，检查 assistant-only loss 掩码与 EOS。
2. 上下文 4,096 起步，rank 16/32、学习率 5e-5～2e-4 中选少量配置；1～3 epoch，按验证集早停。
3. 短跑测 token/s、显存、预计总时长；设置运行时长和预算上限，保存 seed、数据哈希、checkpoint 与训练曲线。
4. A/B 路线使用同源样本分别训练比较；不使用测试集调参，不截断目标答案。

## 交付物

- 训练配置、adapter 与运行 manifest。
- 首轮训练曲线和验证结果。

## 验收准则

- [ ] 训练前掩码可视化确认用户 token 不计损失、答案和 EOS 正确计入。
- [ ] adapter 保存重载后输出正常，训练可从 checkpoint 恢复。
- [ ] 验证集相对基线的收益、退化类别及预算有记录；无提升先诊断，不自动扩规模。
- [ ] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 2026-11-20 T15-QA-001～003：T11 JSONL source-backed `source_key` 按 `[source_id, version]` 验证后恢复可哈希身份；实际 train 文件先核至少 2,000 行，再按规范化输入去重重算有效训练数、类别分布，并逐样本核 prompt/schema/请求消息、答案 T01/T07/T09 有效性及 sample ID；不得仅信 manifest 的 `coverage`。checkpoint 的已存与当前累计时间/费用均需严格有限非负数，NaN/Infinity/布尔拒绝。真实 tokenizer 测试支持 `COOK_DISTILL_TOKENIZER_DIR` 指向同一已锁定模型路径；未安装训练依赖的根环境跳过该实际模板测试，固定 finetuning 环境必须运行。所有完整数据/预算 fixture 仅检验格式，不产生真实训练资格。

- 负责人 / 日期：DEV / 2026-11-20；仅离线工具阶段。
- 配置及数据版本：`t15-pilot-1.0`，固定 T02 tokenizer，T11 双路线 packs 与 T12 request-only baseline 的版本化清单；无真实训练数据或预算冻结记录。
- 预检在任何模型/optimizer 载入前核对 T10 Gold、T11 两路线文件 SHA/行数/资格及逐样本 Gold 身份排除、同原始请求/输入及 split、T12 配对基线、固定 tokenizer/prompt/schema/模型权重 SHA 与外部冻结预算；缺项立即退出。配置限制 rank 16/32、学习率 5e-5～2e-4、1～3 epoch、至少 4096 上下文、固定 seed、验证早停间隔、运行时间/显存/费用上限。TRL/PEFT 对象仅构造，不执行 optimizer。
- 掩码依据固定 tokenizer 真实非思考聊天模板逐 token 对比 prefix/full/答案/EOS；system/user token、模板尾部和批 padding 为 `-100`，答案及 EOS 才有 loss；目标超长直接拒绝。checkpoint 恢复接口绑定 preflight 哈希并要求累计时间与费用不回退。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_pilot_training.py` → 4 passed（固定真实 tokenizer，全部自编格式）；根环境全 `finetuning/tests` → 218 passed、2 skipped（根环境未安装 TRL/Transformers），Ruff 全目录通过。固定 tokenizer 的自编 `{"ok":true}` 掩码可视化：24 个前缀 token `........................`、6 个答案及 EOS token `AAAAAA`、1 个模板尾 token `.`；`A` 表示计 loss，`.` 表示 `-100`。真实 adapter、恢复、吞吐、训练曲线、收益和退化类别全部 `NOT_RUN`。
- 产物链接：[预检/掩码模块](../../../finetuning/src/recipe_distillation/pilot_training.py)、[预检 CLI](../../../finetuning/scripts/prepare_pilot.py)、[配置](../../../finetuning/configs/t15-pilot-v1.json)、[自编测试](../../../finetuning/tests/test_pilot_training.py)。
- 已知限制与后续动作：真实 Gold 0、T11 合格 2,000 train 未生成、T12 原模型基线未运行、T01/T19 预算未冻结，因此不得启动真实模型训练，包括试点；自编格式测试不构成训练验收。训练执行器可先用隔离 Toy 测试开发；真实 adapter/曲线仍须前置门槛达成且预算冻结后验证。

## 最新执行状态（2026-11-20）

- 状态：预检组件已集成a3ec17b；执行器部分完成、独立QA失败后修复中，整项未验收。
- DEV：6d38318增加受控执行器；c3fef94显式train/eval微批1、梯度累计8，尚待集成。
- QA：0f7ceb4独立首验6d38318，5pass3xfail；真实固定tokenizer的自编2k联测1pass1xfail。四项缺口为非有限loss过滤、热预算NaN、恢复峰值显存、T01冻结目标缺失；唯一队列编号T15-RUNNER-QA-001..004，报告原编号保留历史。
- QA报告位于distill/qa的finetuning/reports/qa/t15-runner-initial-6d38318.md；不能在缺口关闭前集成执行器。
- 全部训练控制测试仍为Toy或自编格式；目标模型训练、真实checkpoint恢复、adapter重载、曲线与收益NOT_RUN。

- 2026-11-20 固定c3fef94+2649544复测QA7bff4d6：RUNNER-001..004工具范围关闭；快速18pass1xfail，固定tokenizer自编2k正反及目标类型边界7pass/358.50s，MAIN核实退出码收据为0。RUNNER-005受控tiny-smoke仍缺失；新增RUNNER-006 P1，首次回调前失败30秒未记入已有150秒账本。后两项修复前执行器保持未验收。报告：[指定版本复测](../../../finetuning/reports/qa/t15-runner-fixed-2649544.md)。

- 2026-11-20 02781a4经独立QA ad881a5复测22 passed，RUNNER-006在Toy控制流范围关闭：训练/构造失败段时间记账、非法NaN不写坏账本、原异常保留。报告：[异常账本复测](../../../finetuning/reports/qa/t15-runner-error-budget-fixed-02781a4.md)。RUNNER-005冒烟入口仍开发中，真实训练未执行，执行器未集成。

- 2026-11-21 独立QA 37bc151验收冒烟入口8de01d1，35项通过、3项预期失败。RUNNER-005在工具范围关闭。新增RUNNER-007：无效adapter、空曲线、无效重载证据可穿过正式试点校验。真实训练未运行。[初验报告](../../../finetuning/reports/qa/t15-tiny-smoke-initial-8de01d1.md)

- 训练执行器及独立用例已集成至 `407643e`。独立报告 `89120a7` 在固定环境通过36项，RUNNER-007在工具范围关闭。[复测报告](../../../finetuning/reports/qa/t15-tiny-smoke-proof-fixed-d5d3d39.md)
- 主分支定向回归46项通过、2项失败，旧计数夹具缺当前T12规则绑定，独立QA修复中。真实目标模型训练、恢复和收益评估均未运行。

- 旧计数夹具已由独立QA 5edf8dc修正并集成至3648774，原计数断言保留。QA 48项通过，主分支T15/T16联合59项通过。2,000行正向预检仍待恢复固定权重，真实训练未运行。

- 固定权重通过SHA-256校验后，主分支6f08b1a的2,000行自编预检批次8项通过，退出码0（365.38秒）。使用锁定tokenizer、配置和权重文件校验，未加载模型或运行优化器。收据：finetuning/artifacts/t15-6f08b1a-verified-weight.xml。真实Gold、训练数据与训练验收仍待完成。

## App 真实回执分词预检

用 T02 固定的 Qwen3-0.6B tokenizer（`c1899de289a04d12100db370d81485cdf75e47ca`）和 `mask_assistant_answer`，在 4,096 token 上限下对 4 条待审 App 回执完成离线预检。使用实际系统提示词、请求文本和规范化 JSON；未写出训练集。

| 回执 | 完整 token | 屏蔽前缀 | 计入损失的答案及 EOS | 屏蔽模板尾部 |
| --- | ---: | ---: | ---: | ---: |
| `first-revalidation.json` | 1545 | 1138 | 406 | 1 |
| `three-times.json` | 2826 | 1677 | 1148 | 1 |
| `name-first.json` | 799 | 782 | 16 | 1 |
| `two-times-repair.json` | 1671 | 1249 | 421 | 1 |

四条的计入损失位置数量均与答案及 EOS 数一致。结果仅证明这些回执可按现有掩码编码，T11 入库、正式训练和质量评测仍未运行。

## 2026-12-15 App 输入预检

78 条 App 回执以固定版本分词器做完整消息和答案掩码预检，4096 token 内两模型共同容纳 67 条，9 条均超限，烤鱼和水煮肉片仅 0.6B 超限。未截断、未训练。0.6B 最长 5519 token。超限样本保留原始回执，审核纠正后需重新计数。本地报告见 `finetuning/data/t08-app-deepseek-initial/paired-mask-preflight-78.json`。


## App 真实小样本试跑

2026-12-17 已用 8 条训练、4 条验证、2 条备用的真实 App 对话完成 Qwen3-0.6B 本地 LoRA 试跑。适配器保存重载、推理、App 解析及默认厨房排程已执行。v1 一步 2/4 通过 App 结构校验，均发现语义错误。v1、v2 八步均 0/4 通过 App 校验。不能替代 DeepSeek，未启用生产模型。

| 试验 | 验证损失前后 | 有效 JSON | App 解析 | 默认厨房可排 |
|---|---|---|---|---|
| v1 一步，逐条 | 0.9790 → 0.8338 | 4/4 | 2/4 | 2/4 |
| v1 八步，合并后批量 | 0.9790 → 0.6250 | 0/4 | 0/4 | 0/4 |
| v2 八步，合并后批量 | 0.8860 → 0.5801 | 1/4 | 0/4 | 0/4 |
| 原 DeepSeek 参考答案 | 不适用 | 4/4 | 4/4 | 3/4 |

v1 一步中凉拌莴笋和黑鳕鱼出现零时长。冬瓜桑拿鸡将蒸制从 900 秒改为 150 秒且未用蒸锅，朱雀汤把沸水冲蛋改为炒制。教师答案的冬瓜桑拿鸡在默认厨房缺蒸锅。v1 八步出现连续组重复生成。只重排顶层键的 v2 八步仍有 3 条 JSON 格式错误、1 条结构错误。验证损失下降无法证明生成可靠。试跑不作为正式基线、Gold 或发布指标。

DEV 388e5b5、bd3b37d、de6990d 经独立 QA 后分别集成至 ef3c627、f9a9ba3、93692cf。RTX 2080 Ti 实跑。命令见 finetuning/README.md。数据在 finetuning/data/app-smoke-v{1,2}.zip，指标及适配器摘要见 finetuning/reports/app-smoke-20261217.json。原始预测、评分和权重保存在 finetuning/artifacts/ 下对应试验目录。

主分支 App 定向 137 项通过。根环境缺 safetensors，改用微调环境全量运行 finetuning/tests，1206 通过、2 失败、5 跳过。补齐 Qwen3.5 本地模型路径并重放独立冒烟后，使用 comparison 环境重跑 7 项和相关用例共 8 项通过。未宣称单环境全绿。

2026-12-20 执行器 39eb8ef 已集成。独立 QA 覆盖 7 项测试、14 条真实掩码检查和微型 CPU LoRA 恢复。2,000 条试验训练尚未启动，目标一轮 250 次更新，每 10 次保存。仅在输入摘要、配置与权重匹配时恢复。

从仓库根目录运行。仅在 pack-v1 已生成 manifest.json 且显存充足时启动，已有中断检查点时在第一条命令末追加 --resume。评测仅覆盖 4 条生成，完整验证损失使用全部验证样本。

```bash
export PYTHONPATH=backend:finetuning/src
OUT=finetuning/artifacts/app-2k-v1
OMP_NUM_THREADS=2 finetuning/.venv/bin/python finetuning/scripts/run_app_sft.py --data finetuning/data/app-2k-v1/pack-v1 --output "$OUT"
.venv/bin/python finetuning/scripts/score_app_smoke.py --data "$OUT" --output "$OUT"
```

### 2026-12-20 真实检查点恢复

第 1–10 步未使用激活重计算，峰值 19,154,770,432 字节超过配置 16 GB，不能记为预算通过。第 10 步读取 checkpoint.pt 核对 392 个适配器张量、非空优化器、历史和清单摘要，再中断原进程。DEV b264175、集成 090f14c，QA 12 项通过。使用上面的训练命令加 --resume --gradient-checkpointing，保留随机状态，真实恢复至第 13 步，第二段当时峰值 3,712,012,288 字节。后续每次恢复需重复这两个选项。新训练建议从第一步加 --gradient-checkpointing。保留第一段 metrics-before-recompute.json。

真实训练完成 250/250 步。独立 QA 在 e4c241a 核对 2,000+16 条隔离、最终权重和检查点逐张量一致。验证损失 0.969391 → 0.329337。T15-APP-DAG-001 开放，首段超预算。仅工程试验完成，[详细报告](../../../finetuning/reports/app-2k-v1.md)。
