# T01 最终复测：3a8fbfe

- 日期：2026-11-18。
- 被测 DEV commit：`3a8fbfe`（基于 `516dd9d` 和 `4c3a063`）；在独立 QA worktree 精确 cherry-pick 为 `dafc730`。未测试 DEV 未提交的 T02 内容。
- 结论：**PASSED，限 T01 契约验收**。T01-QA-001、T01-QA-002 均已复测关闭。目标 CPU 性能发布验收仍为 **BLOCKED**。
- 历史失败证据保留在 `t01.md` 与 `t01-retest-516dd9d.md`，此前结果不改写。

## 复测范围与结果

| 核查项 | 结果 | 证据 |
| --- | --- | --- |
| 原文缺失 `servings` 时标注程序默认 | PASS | 标准成功输出包含 `recipe.servings` 于 `program_default_fields`；旧 xfail 已改为正常断言。 |
| 嵌套默认字段与显式字段区分 | PASS | 食材 `role`、`scaling` 及其嵌套 `mode`，任务 `attention_type` 等被标记；显式 `duration_seconds`、食材 `quantity` 未标记。 |
| 已构造 `Recipe` 对象输入 | PASS | `TaskResult` 从保持 `model_fields_set` 的 Recipe 对象提取缺失字段路径。 |
| JSON 往返 | PASS | `TaskResult.model_validate_json(first.model_dump_json())` 后，完整 `program_default_fields` 与首次结果相同。 |
| 伪路径、遗漏、重复 | PASS | 不存在的路径、携带空列表而遗漏隐式默认、重复路径均被拒绝；不能用这些输入抹除默认标记。 |
| 原五类例子、模式和状态边界 | PASS | T01 原测试和独立矩阵测试全部通过。 |

```text
工作目录：/tmp/recipe-distillation-qa
命令：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa finetuning/tests/test_contract.py
结果：72 passed in 0.65s；exit 0
```

只运行指定 T01 范围测试；未调用付费服务、下载模型、进行训练或重复 MAIN 已完成的全后端基线。

## 缺陷状态与限制

- `T01-QA-001` / T01 / 初版 `4c3a063` / P1：**CLOSED**。`516dd9d` 在直接输入时增加标记；`3a8fbfe` 通过标准 JSON 往返后仍保留标记，完整复测通过。
- `T01-QA-002` / T01 / `516dd9d` / P1：**CLOSED**。`3a8fbfe` 修复往返丢失路径，正常回归测试通过。
- 性能发布验收：**BLOCKED**。目标 CPU、RAM、并发、时延与内存上限、自动通过及回退率目标尚未冻结；开发机 RTX 2080 Ti 的存在不替代目标 CPU 或实测训练结果。
- T07 尚需定义模型抽取字段证据；T10/T12 尚需金标准与实际评测。T01 通过不表示任何质量、成本或性能门槛已实测达到。
