# T03：数据存储、来源与版本管理

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：已验收（存储工具/自编格式样例）；本任务不含真实训练数据。
- 范围：首版。
- 前置任务：[T01](./scope-contract.md)。
- 负责人：DEV；开始日期：2026-11-18；Schema 版本：1.0。

## 任务描述

建立可追溯的原文、教师标签、人工审核及数据集快照结构。

## 实现方案细节

1. 用 SQLite 管理任务状态和元数据，原文/标签以 JSONL 或 Parquet 导出；按 raw、clean、labeled、reviewed、splits 分层存储。
2. 定义 source_id、content_hash、family_id、URL、抓取时间、许可依据、教师/提示词版本、证据片段、估计字段与审核记录。
3. 训练记录包含原文和模式，不能只有菜名；原文变更生成新版本，禁止覆盖已发布快照。
4. 为每批产物生成 manifest：记录数、各文件哈希、schema_version、父版本和生成配置；支持按状态断点恢复。

## 交付物

- 数据 Schema 与存储目录约定。
- 样例数据包及快照 manifest。

## 验收准则

- [x] 任一训练记录可追溯到原文、标签生成配置及审核结果。
- [x] 同一输入重复导入不重复创建记录；失败和重试状态可查询。
- [x] 快照重新导出记录数和内容哈希一致；无凭证进入数据文件（含拒绝敏感键、凭证样式文本及 URL 凭证的测试）。
- [x] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；QA 尚未验收。
- 配置及数据版本：Schema `1.0`；`sample-v1` 是自行编写的结构示例，manifest 声明 `training_eligible: false`，不计入金标准或真实训练集。
- 验证命令与结果：首版 `PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests` → 23 passed；QA 边界修复后同一命令 → 39 passed in 1.85s；`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_snapshot.py finetuning/examples/t03_synthetic/sample-v1` → `verified sample-v1: 5 layer records`。Ruff 下载中，lint 当前 `NOT_RUN`，不把编译检查当作 lint。
- 产物链接：[SQLite/快照代码](../../../finetuning/src/recipe_distillation/data_store.py)、[单测](../../../finetuning/tests/test_data_store.py)、[合成样例包](../../../finetuning/examples/t03_synthetic/sample-v1/manifest.json)、[验证脚本](../../../finetuning/scripts/verify_snapshot.py)、[目录说明](../../../finetuning/README.md)。
- 已知限制与后续动作：QA 指出的敏感键各种大小写/驼峰/蛇形/连字符/拼接形式、父版本路径穿越、manifest 文件路径穿越及布尔计数均已在开发分支修复；仅显式允许 token 计数和 tokenizer 元数据键，其他含敏感片段的配置宁可拒绝。校验固定层集合、逐行层名、总记录数、哈希及 symlink，待 QA 复测。状态恢复 `recover_running()` 只能在确认没有活跃工作进程时调用；T09/T10/T11 仍需完成证据语义核查、真实人工审核与无泄漏切分。本文自编示例的 `approved` 仅为格式演示，不能替代实际审核。快照不可覆盖由导出接口保证；文件系统管理员仍可修改文件，消费者须运行哈希验证。未执行真实数据采集、教师调用或训练。

## 最终验收记录

- 状态：已验收（T03存储契约与样例）。
- 开发 Commit：`52e2536`、`d71e793`、`cb49b56`、`6464ee9`。
- 测试 Commit：`71692fa4cd342468184e01bdd5ce7b423f86f967`；主分支集成：`6ea6369`。
- 测试结果：136 passed，exit 0；样例五层记录校验通过，92包离线锁检查通过；见[最终复测报告](../../../finetuning/reports/qa/t03-retest-6464ee9.md)。
- Bug：T03-QA-001～006均关闭；此前各阶段失败记录保留，不改写为通过。
- 限制：自编样例training_eligible:false；未建立真实数据/人工金标准。Ruff尚未运行，真实模型/训练未验收。调用方仍须避免提交无特征的真实凭证，检测规则不是任意秘密识别器。
- 日期：2026-11-18。此前“待复测”为历史开发记录，以本节最终状态为准。
