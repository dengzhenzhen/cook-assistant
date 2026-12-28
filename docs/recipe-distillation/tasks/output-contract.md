# T07：模型输出与 Recipe 转换契约

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：已验收（T07约定范围；不等于真实SFT/模型质量/生产性能验收）。
- 范围：首版。
- 前置任务：[T01](./scope-contract.md)、[T03](./data-schema.md)。
- 负责人：DEV；开始日期：2026-11-18；输出契约版本：1.0。

## 任务描述

定义直接输出 Recipe 和精简抽取两条实验路线，降低小模型无意义的生成负担。

## 实现方案细节

1. A 路线复用项目 Recipe；B 路线定义食材、操作、明示时间设备、依赖候选和证据引用的精简 Schema。
2. 规定任务局部 ID、未知/估计字段表示及字段级 evidence；UUID、默认值和单位换算由转换器生成。
3. 列出两个 Schema 到相同最终 Recipe 的映射，引用现有 schemas.py、quantities.py、cook_scheduler/models.py。
4. 为 only-name 资料不足与完整正文模式分别提供示例，防止教师和学生使用冲突的系统提示。

## 交付物

- 版本化 JSON Schema。
- 字段映射表和成对示例。

## 验收准则

- [x] A/B 两条路线有配对示例并转换到可校验 Recipe。
- [x] 未知、缺失、原文明示及估计四类语义不混淆。
- [x] 契约覆盖 dependencies、resources、holds、continuous_groups 的表达和证据要求。
- [x] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；QA 尚未验收。
- 配置及数据版本：A/B `output_version=1.0`；例子为自编合成文本，没有教师标注或人工金标准。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/make_t07_examples.py` → 生成配对示例且两路最终 Recipe 相同；`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/export_output_schemas.py` → 导出两个 JSON Schema；字段分隔符回归后 `PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests` → 68 passed（含 T07 35 tests）；`UV_CACHE_DIR=finetuning/cache/uv UV_TOOL_DIR=finetuning/cache/tools UV_TOOL_BIN_DIR=finetuning/cache/bin uvx --offline --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。
- 产物链接：[详细契约与映射](../../../finetuning/OUTPUT_CONTRACT.md)、[转换代码](../../../finetuning/src/recipe_distillation/output_contract.py)、[A Schema](../../../finetuning/schemas/direct-v1.schema.json)、[B Schema](../../../finetuning/schemas/layered-v1.schema.json)、[配对示例](../../../finetuning/examples/t07_pair.json)、[只有菜名示例](../../../finetuning/examples/t07_name_only.json)、[单测](../../../finetuning/tests/test_output_contract.py)。
- 已知限制与后续动作：QA 首轮发现 `鸡蛋12个` 可误支持数量 `2`、`翻炒2分钟` 可误支持两口炒锅；复测发现同段其他句子的“另备2口炒锅”可误作翻炒需求，且感叹号等句终符可绕过初版分句。随后 QA 发现泛 Unicode 标点分句把合法 `鸡蛋：2个` 拆断。DEV 已改为目标操作同句校验并区分句边界与字段内标点；A/B 两路均有回归测试，独立 QA 复测仍待执行。字段依据的保守值/关系检查不能自动证明复杂依赖或连续操作在业务上成立；T09/T10 仍需人工及规则复核。尚无真实模型输出、训练效果或 CPU 性能结果；本项仅固定契约。

## MAIN最终验收记录

- 开发版本：`c79db34`；独立QA提交：`5965c3e`；集成检查点：`b4de871`。
- 独立QA报告：[t07-retest-b1e2734.md](../../../finetuning/reports/qa/t07-retest-b1e2734.md)。
- 集成后验证：后端与finetuning全量回归325 passed，Ruff通过。历史失败和修复报告保留，以本节为当前验收状态。
- 实测范围：A/B合成契约、数量/证据/资源归属、未知估计语义及77项定向回归；T07-QA-001～004关闭。真实数据上的复杂语义与调度审核由T09后续完成。

T08 真实菜谱回放发现，逐字证据中的「2 个人吃」此前无法支持显式份量。T07 现识别简繁体「个人吃／個人吃」和对应「食用」写法，仍验证原文证据及人数。新增完整转换回归；T07/T08 定向 65 项通过。真实样本通过份量校验后仍因食材用量证据被拒绝。

T08 真实输出曾将「2~3 分钟」标为明确的 180 秒。T07 的显式时长检查现按原文定位区间，即使教师只引用区间端点，也不能以此证明精确用时；原有估计用时及标记规则保留。Direct 与 Layered 的三种区间写法回归均通过，T07/T08 定向共 68 项通过。保留的昂刺鱼豆腐汤真实回复经离线重放，在精确时长校验被拒绝，未作为教师候选使用。

同单位双端区间的开发修复固定于 `5a8823c`，T07/T08 定向 111 项通过。在真实试跑答复上单独重放字段证据，橄榄油 `10ml - 15ml` 支持模型保留区间，香肠原文别名仍无法证明模型使用的具体名称。整条真实回复仍未通过，固定实现待独立 QA，未合入。

区间修复 `5a8823c` 的独立 QA `cddbabe` 共 107 项通过，含完整双端区间、截断端点、近似量、混合单位及别名反例。主分支合入 `edaee19`、QA 用例 `7e075e8`，T07/T08 定向合入回归 111 项通过。真实样本范围按字段逐项检查，未将整条失败回复升级为候选。
