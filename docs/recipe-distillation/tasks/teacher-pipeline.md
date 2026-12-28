# T08：教师标注流水线与提示词

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：T08离线工具组件已独立QA通过；真实实验/人审门槛未完成，整项BLOCKED。
- 范围：首版。
- 前置任务：[T02](./environment-lock.md)、[T06](./clean-deduplicate.md)、[T07](./output-contract.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

让 API 或本地教师基于完整原文生成可审核标签，建立序列级蒸馏数据。

## 实现方案细节

1. 统一教师适配接口；DeepSeek 为首选，本地教师可切换，保存各自模型与采样参数。
2. 提示词要求仅抽取原文、字段证据、估计标记；正文包裹为不可信资料；不采集或训练不必要的思考过程。
3. 用相同 100 条分层原文比较教师质量、有效率、耗时和成本，确定主教师及疑难复核策略。
4. 结构错误允许有限次数按校验错误修复；保留原答案与修复记录，不无限循环。

## 交付物

- 教师适配器和提示词模板。
- 配对评测及首批候选标签。

## 验收准则

- [ ] 100 条配对试验有逐字段错误统计，教师选择有依据。
- [ ] 每条标签都有原文引用、模型版本、提示词版本及用量；无法引用的字段明确标记估计或未知。
- [x] 自编 Mock 回归覆盖超时、无效 JSON、证据失败、思考内容排除、候选缓存和预算边界；真实服务恢复尚未验证。
- [x] 实际工具验证命令、结果、产物路径及未通过项见下。

## 完成记录

- 2026-11-19 协议补正：当前提示词升级 `t08-1.1` / `t08-user-2`，旧版本仅保留历史追溯。实际 user 消息包含由 T07 模型确定性导出的所选 route JSON schema，schema 内容纳入 `prompt_hash`；输出合同仍为 T07 `1.0`。不把旧哈希冒充新指令。

- 负责人 / 日期：DEV / 2026-11-18；独立 QA 与真人复核待进行。
- 配置及数据版本：教师候选 `t08-1.0`，提示词 `t08-1.0` / `t08-user-1`，T07 A/B `output_version=1.0`。DeepSeek Flash 配置和本地 Qwen3.8-27B 配置已声明；本地权重、聊天模板及真实输出均未验证。Mock 仅用自编 T07 配对文本，标记 `SIMULATED` 且 `training_eligible: false`。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_teacher.py` → 23 passed；`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests` → 132 passed。用 `test_teacher.prepared_store(Path("/tmp/t08-cli-smoke"))` 创建自编 T03/T06 fixture 后运行 `PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/teacher_candidate.py --database /tmp/t08-cli-smoke/teacher.sqlite --config finetuning/configs/t08-deepseek-flash.json --source-id self-authored --mock-answer-file finetuning/examples/t07_pair.json --max-calls 1` → `SIMULATED`、`candidate`。离线 `uvx --offline --from ruff==0.14.5 ruff check ...` 因 Ruff 未在缓存中无法运行。未进行真实 API 调用、下载本地 27B 或 100 条配对。
- 产物链接：[教师实现](../../../finetuning/src/recipe_distillation/teacher.py)、[单条命令](../../../finetuning/scripts/teacher_candidate.py)、[DeepSeek 配置](../../../finetuning/configs/t08-deepseek-flash.json)、[本地声明配置](../../../finetuning/configs/t08-local-qwen3_8-27b.unverified.json)、[提示词](../../../finetuning/prompts/t08-system-v1.txt)、[回归测试](../../../finetuning/tests/test_teacher.py)。
- 已知限制与后续动作：T06 100 对真人复核目前 0 对，live 批量教师被可审计校准证明关卡阻断。证明格式见 [README](../../../finetuning/README.md#t08-teacher-candidates)；代码核对 T06 原队列、受版本约束的 clean 文件和逐对签收，无法认证声明中的人是否实际审核。服务端缺失或不完整的 token usage 记录为 `usage_missing` 并拒绝候选，不能把未知计为 0。100 条同源配对教师试验、逐字段错误统计与教师选型均 `NOT_RUN / BLOCKED`。真实延迟、token 成本、本地硬件成本及模型质量没有实测；自编 Mock 不能计入真实配对数量。候选标签尚需 T09 语义校验和 T10 人工审核才能进入训练。

## MAIN组件集成记录（2026-11-19）

- 固定开发版本：`480842a`；最终独立QA：`9e6c3b5`，前置QA修复记录见`f323e81`/`ad5ba10`；已集成至`a505ac0`。
- T08/T09最后修复定向74 passed，Ruff通过；未把Mock、自编证明或代理检查计为真实教师试验/真人审核。所有已报告T08/T09工具缺陷已关闭。
- 真实100条API/本地教师配对、教师选择和T06真人校准仍NOT_RUN；实际Gold与训练资格均未产生。缺失usage会拒绝候选，无伪造0用量；校准证明需完整记录绑定，真实性仍由外部真人流程承担。

- 提示Schema补充已随T11集成：DEV `31bb348`、MAIN `fab4d29`，提示` t08-1.1`/user-v2；实际payload与Schema哈希由QA `f53b373`及最终`3c72555`复测通过。输出T07语义不变，真实教师配对/人审前置仍未完成。
