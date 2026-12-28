# T15 LoRA 首轮训练独立 QA 验收矩阵（固定实现前）

- 日期：2026-11-20。依据 `docs/recipe-distillation/tasks/lora-pilot.md`、主计划 6.1/6.2、`finetuning/BUDGET.md`、T02 固定环境、T11 `pack_training.py`/`training_protocol.py` 与 T12 `request_only_base` 基线。仅准备固定版反例；未读取 DEV WIP，未执行 optimizer、下载模型或真实训练。
- 真实合格 2,000 train、真人 Gold、T06 真人校准、目标 CPU 指标、GPU 训练时长/预算上限尚未同时冻结。T15 真实 adapter、吞吐与质量当前 **NOT_RUN / BLOCKED**。T02 未训练 adapter 的加载冒烟不能代替 T15 训练/恢复验收。

| 关卡 | 固定版到达后的独立证据与反例 |
| --- | --- |
| 训练前 fail closed | 只接受 T11 `training_eligible=true`、固定版本且文件 count/SHA/样本数/分组/Gold 排除均重验通过的 pack；未审核、SIMULATED、Gold0、缺 T06 校准、缺配置/数据/模型锁或训练预算/最长期限时，在创建 optimizer/adapter/输出目录前拒绝。仅有 T11 自编 fixture 时可验证 gate，不能启动真实训练。|
| 聊天模板与掩码 | 对 T11 `messages(request,source_text,route)` 的固定 `PROMPT_SHA256`、T02 tokenizer/chat template hash、`enable_thinking=False` 用**真实固定 tokenizer**分别编码 system、user、assistant。loss mask 的 system/user/padding 全为 ignore index；assistant 答案全部及 EOS 为可学习 token。用户原文含字面 `assistant`、`<|im_start|>` 或 EOS 文字时仍按实际模板边界划分，不依字符串搜索误开掩码；答案开头/末尾不丢 token。输出首尾 token/labels 的可审计小样本可视化。|
| 长度与无截断 | 4,096 上下文起步，使用真实模板后的 token 长度，不用字符数。近边界与超边界样本：完整 prompt+assistant+EOS 容纳才训练；超长计数/隔离或明确调整配置，不能只裁掉答案后仍算样本。长用户原文保留 T07 证据引用一致性。|
| A/B 可比性 | direct/layered 从同一 T11 source family/样本身份生成，训练 pack 的 train/validation/test/challenge 先按 family 切分且不交叉；同 Gold 排除规则。A/B 各自非成功标签路线及目标 schema 与 T11 一致；相同模型 revision、seed、batch/step、预算与验证协议，唯训练目标路线不同。验证/测试不进入训练、增强、早停或超参选择；T12 原模型基线仅取 `request_only_base`，不能混 `given_source_diagnostic`。|
| 小样本冒烟与恢复 | 有权限且前置真数据/预算满足后，先很短训练测 token/s、峰值显存、预计总时长，再进行 1～3 epoch、rank 16/32 和小范围学习率试验。检查 adapter 保存→重载在同输入输出可复现；从 checkpoint 恢复 optimizer/scheduler/RNG/步数和累计 token，不只重载权重。Toy/Mock 恢复只证明序列化接口，不算真实 adapter 恢复。|
| 不可覆盖与预算 | manifest 绑定 T11 pack/Gold SHA、样本/分组列表、模型/tokenizer/template hash、LoRA rank/target modules/学习率/seed、代码/环境版本；同产物版本拒绝覆盖。重启从已用时长/费用/步数扣除剩余预算，超时/超额前停止并保留失败/中断状态；时长和 token/s 必须实测，不能借主计划示例演算。|
| 早停与选择 | 只用固定 validation 指标/频率/最小改善/耐心值做早停与 checkpoint 选择；test/challenge 仅最终一次离线评估。用监控调用记录验证一次只读、测试集修改不影响训练过程的反例核查。最终同 T12 基线比较收益、退化类别、A/N、A/E、条件正确性、来源支持、关键依赖和拒答；无提升先诊断，不自动放大规模。|
| 发布边界 | 清晰区分配置/掩码静态验收、局部 tokenizer 冒烟、真实 optimizer 短跑、完整 adapter、T12/T16 质量与目标 CPU 发布。真实训练曲线、恢复、吞吐、显存、成本和预算未测时逐项 `NOT_RUN`，不能用 2,000 token/s 演算或未训练兼容性 adapter 标为通过。|

## 固定接口与当前阻塞

T11 `t11-1.0` pack 配置要求规范化非重复有效 train ≥2,000、context 4,096、answer 2,048，并记录实际原始/增强数、Gold 排除和 tokenizer 版本。T11 协议 `t11-response-1.1` 提供 T07 direct/layered 与 T01 非成功联合答案、版本化 system 提示及完整 schema；T12 固定基线 `t12-1.0` 使用本地 loopback、原模型 revision 与 `request_only_base`。T01 `BUDGET.md` 明确目标机器、SLA、最大训练支出/时长未知；真实训练前还需补齐这些约束与训练数据资格。QA 固定版到达后只测试已授权的离线工具/掩码线路，不据自编 fixture 启动真实训练或声称模型收益。
