# T09：标签语义校验与调度难例

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：T09离线工具组件已独立QA通过；真实实验/人审门槛未完成，整项BLOCKED。
- 范围：首版。
- 前置任务：[T07](./output-contract.md)、[T08](./teacher-pipeline.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

拒绝格式正确但含幻觉、错误依赖或资源建模问题的标签。

## 实现方案细节

1. 复用 Pydantic、DAG 和引用校验；增加 evidence 存在性、明示数字一致性、资源枚举及重复占用检查。
2. 连续组要求明确操作依据，检测提升外部依赖后成环；不要把原文相邻等同必须连续。
3. 建立黄焖鸡香菇未泡好、米饭浸泡、锅具跨步骤占用等案例；用可控厨房做调度冒烟。
4. 区分标签无效与厨房资源不足：后者不直接认定菜谱错误；不确定语义进入人工复核而非静默修正。

## 交付物

- 语义规则与回归案例。
- 校验结果和隔离队列。

## 验收准则

- [x] 自编 fixture 中有环、未知引用、数字/单位无依据、设备枚举、hold/task 重复占用及错误连续组均被拒绝；真实教师分布未验证。
- [x] 现有 OR-Tools 调度器回归验证被动泡发与独立备料可重叠，热锅组开始前外部泡发完成，跨步持锅阻止其他炒锅任务重叠。
- [x] 版本化队列输出逐条稳定错误码、字段路径、证据、去向和独立可行性；人工误拒率明确 `NOT_MEASURED`，自编 fixture 比率不作为真实质量。
- [x] 实际验证与限制见下。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；独立 QA 待进行。
- 配置及数据版本：T09 规则 `t09-1.0`，输入为 T08 `t08-1.0` 候选与 T07 A/B `1.0`，调度案例全为自编文本/任务。无真实教师标签，无自动 approved 或训练资格。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_semantic_validation.py` → 12 passed；全量 `finetuning/tests` → 147 passed；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。使用 `/tmp/t08-cli-smoke/teacher.sqlite` 的自编 SIMULATED 候选运行 `validate_candidates.py --database /tmp/t08-cli-smoke/teacher.sqlite --output-root /tmp/t09-cli-smoke --version self-authored-v2` → 1 条 `review_required`、2 个 `dependency_relation_uncertain`、可行性 `feasible`、`training_eligible:false`；输出仅为烟测，不是实际数据通过率。
- 产物链接：[规则](../../../finetuning/src/recipe_distillation/semantic_validation.py)、[队列工具](../../../finetuning/scripts/validate_candidates.py)、[回归](../../../finetuning/tests/test_semantic_validation.py)、[工具说明](../../../finetuning/README.md#t09-semantic-validation)。烟测文件在忽略的 `/tmp/t09-cli-smoke/self-authored-v2/`。
- 已知限制与后续动作：T08 真实 100 对教师配对及 T06 真人校准仍未执行；本规则仅对明示证据做保守判断，隐含依赖/连续性不可靠时进人工复核。真实教师通过率和人工误拒率 `NOT_RUN`，需 T10 真人审核后测量；厨房资源不足被单独记录，不作为标签无效。现阶段不能从 T09 队列打包训练数据。

## MAIN组件集成记录（2026-11-19）

- 固定开发版本：`62dec22`；最终独立QA：`9e6c3b5`，前置QA修复记录见`f323e81`/`ad5ba10`；已集成至`a505ac0`。
- T08/T09最后修复定向74 passed，Ruff通过；未把Mock、自编证明或代理检查计为真实教师试验/真人审核。所有已报告T08/T09工具缺陷已关闭。
- 实测范围为自编调度/语义反例与队列工具；真实教师候选通过率/误拒率未测。未知版本与来源错配逐条隔离，不能静默丢记录。
