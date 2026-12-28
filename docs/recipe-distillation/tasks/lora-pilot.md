# T15：首轮 LoRA 蒸馏训练

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：离线预检、掩码和训练配置工具阶段；真实训练 `NOT_RUN / BLOCKED`。
- 范围：首版。
- 前置任务：[T02](./environment-lock.md)、[T11](./split-augment.md)、[T12](./evaluation-harness.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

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
