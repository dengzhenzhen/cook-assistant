# T01 修复复测：516dd9d

- 日期：2026-11-18。
- 被测 DEV commit：`516dd9df3e2d5c8df4e31cc47cdf8dd3c02e1d76`，在 QA worktree 精确 cherry-pick 为 `695b626`；前置 T01 commit 为 `4c3a0637c03eeef3212ee78ceae494aafdbbd7f9`。未读取或测试 DEV 未完成的 T02 工作区。
- 结论：**FAILED**。T01-QA-001 的直接输入场景已修复，旧 `xfail` 已转成正常通过的回归测试；JSON 往返后字段来源标记消失，新增 T01-QA-002。
- 首轮失败记录仍在 `finetuning/reports/qa/t01.md`，不覆盖历史结果。目标 CPU 性能发布验收仍为 **BLOCKED**。

## 验证结果

`program_default_fields` 对字典输入中缺失的 `recipe.servings`、任务字段及食材嵌套默认字段能递归标记，且不标记显式字段；从 `Recipe` 对象构造结果时也能保留缺失信息。调用方在首次构造时提供的虚假字段路径会被重算覆盖。状态/错误码组合及五类样例仍通过。

```text
工作目录：/tmp/recipe-distillation-qa
Python：/root/cook-assistant/.venv/bin/python
命令：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa finetuning/tests/test_contract.py
结果：1 failed, 69 passed in 0.83s；exit 1
失败：finetuning/tests/qa/test_t01_contract.py::test_default_markers_survive_json_roundtrip
关键断言：assert [] == ['recipe.continuous_groups', ...]；首次结果含 23 个默认字段路径，重新解析后为空。
```

没有运行大型模型、训练、付费 API 或全量后端测试。本轮只针对指定 T01 修复提交。

## 缺陷 T01-QA-002

- 任务 / commit：T01 / `516dd9df3e2d5c8df4e31cc47cdf8dd3c02e1d76`。
- 严重程度：P1；状态：OPEN。
- 最小复现：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t01_contract.py::test_default_markers_survive_json_roundtrip`。
- 预期：`TaskResult` 的标准 JSON 序列化再解析后，程序默认字段路径保持一致，不能将默认份数等伪装成原文明示字段。
- 实际：初次 `program_default_fields` 有 23 项，`TaskResult.model_validate_json(first.model_dump_json())` 后变成 `[]`。解析完整 Recipe JSON 时，所有字段均被视为显式提供，`match_status` 覆盖了序列化携带的旧路径。
- 日志：上方 pytest 失败输出；回归测试代码为本报告所述路径。
- 建议：定义可往返的来源元数据处理规则。对初次输入仍应计算或核验默认路径；对标准序列化结果应保留并验证携带的路径，避免不经核验地接受调用方伪造或删除标记。修复后针对 MAIN 指定的新 DEV commit 复测。

T01-QA-001 状态：**部分修复、未关闭**。直接输入现在有 `recipe.servings` 标记，但通过标准 JSON 往返后原问题再现。两个缺陷均不能仅凭测试套件原有用例通过而关闭。
