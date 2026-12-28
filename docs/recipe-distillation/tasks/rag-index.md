# T13：本地菜谱检索索引

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：索引工具已独立QA通过并集成；真实KB/Gold/100外部查询为0，整项BLOCKED。
- 范围：首版。
- 前置任务：[T06](./clean-deduplicate.md)、[T10](./gold-review.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

建立轻量本地检索，为菜名查找和正文术语补充提供资料。

## 实现方案细节

1. 中文分词 BM25，建立菜名别名、食材和设备字段；优先精确菜名/别名匹配再词项检索。
2. 审核通过的 Recipe 可直接读取；正文片段携带 source_id、范围和版本，控制每次候选与上下文长度。
3. 区分运行时菜谱知识库与训练示例库；实验中排除金标准原文及近重复，单列目录命中评测。
4. 制作至少 100 条包含别名、同名不同做法和无结果的查询，统计 Recall@3 与错误匹配。

## 交付物

- 索引构建和查询入口。
- 查询集与检索质量报告。

## 验收准则

- [x] 自编 fixture 验证不可覆盖版本、内容 hash、重建和删除后的新快照不返回旧来源；真实数据更新/删除待审后复核。
- [ ] 100 条查询完成召回和错误匹配评测；记录需人工消歧案例。
- [ ] 索引 manifest 与过滤规则可证明评测答案未泄漏。
- [ ] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 2026-11-19 QA 补正：当前索引格式 `t13-1.1`，旧 `t13-1.0` 是未发布工具草案。非 `no_result` 查询若无目标则拒绝，防止空 `ordinary` 混成 100 条。manifest 绑定 `query_report_sha256`，读取核查报告 hash 与 query_count；旧格式缺报告哈希保守拒绝。未知汉字回退切分不再吞掉下一已知词首字。真人标注质量尚未实测。

- 负责人 / 日期：DEV / 2026-11-19；仅离线工具阶段。
- 配置及数据版本：`t13-1.1`；确定性字典最长匹配中文分词与 BM25 完全在 Python 标准库实现，无新增下载/依赖。`experiment` 与 `runtime` 用途在 manifest 中固定；实验索引必须复用 T11/T10 Gold verifier、审核有效 T10 Recipe 及至少 100 条外部标注查询，运行时版本即使建成也不能作为实验索引。菜名与目录别名先于 BM25，后者使用食材、设备、正文词项。片段为原文起止偏移与 source ID/version，预算以字符数计，供 T14 再按真实 tokenizer 管理模型上下文。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_rag_index.py` → 8 passed（自编 fixture）；`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests` → 199 passed；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。实验 build CLI 缺 Gold 时 exit 2 `T10 frozen gold manifest is absent`，未创建索引或联网。
- 产物链接：[索引/查询模块](../../../finetuning/src/recipe_distillation/rag_index.py)、[非交互CLI](../../../finetuning/scripts/rag_index.py)、[实验配置](../../../finetuning/configs/t13-experiment-v1.json)、[运行时配置](../../../finetuning/configs/t13-runtime-v1.json)、[自编回归](../../../finetuning/tests/test_rag_index.py)、[说明](../../../finetuning/README.md#t13-reviewed-local-recipe-index)。
- 已知限制与后续动作：T10 真人审核 0、冻结 Gold 0，真实审核 Recipe 索引、至少 100 条真人标注查询、Recall@3 和错误匹配实测均未运行。自编 fixture 只测行为，不能计入 100 或质量报告。外部 reviewer 身份声明由真人流程认证；本地字典分词和字符预算须在真实中文查询上复核，T14 再约束 token 上下文。更新/删除采取不可变新版本重建，无原位修改。

## MAIN组件记录（2026-11-19）

- T13 DEV 1e8252d / QA7c9ec78 / MAIN b61b2bf，001–003关闭，12项定向通过。真实检索质量/100外部标注查询尚未执行。
- 集成全回归604 passed，详见[集成报告](../../../finetuning/reports/evaluation-retrieval-integration.md)。保留历史开发/QA记录，以当前未完成项为准。
