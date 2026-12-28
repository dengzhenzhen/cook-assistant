# T07 独立 QA 终验：b1e2734

- 日期：2026-11-18；DEV `c79db34` 精确 cherry-pick 为 QA `b1e2734`。T02 修复 `eca77cd` 后续取版为 `ea5758b`，不改变 T07 转换器。
- 基线：`t07-a24146c.md` 的 QA-001/002、`t07-retest-c158725.md` 的 QA-003、`t07-retest-ec6ad46.md` 的 QA-004；历史失败报告保留。
- 结论：**T07 输出契约通过独立 QA 验收；T07-QA-001～004 关闭**。本结论限于版本化 Schema、合成文本的字段依据约束及 A/B 确定性转换。

## 修复复测与原验收项

| 检查 | 独立结果 |
| --- | --- |
| QA-001 / 食材数量 | 原文 `鸡蛋12个` 不支持输出 2，A/B 均拒绝。 |
| QA-002 / 资源数量 | `翻炒2分钟` 不支持两口炒锅，A/B 均拒绝；同任务 `用2口炒锅` 均接受。 |
| QA-003 / 跨句归属 | 库存句 `另备2口炒锅` 的数量不能归到后句翻炒任务；14 种中英文与 Unicode 句/行边界 × A/B 均拒绝，即使 evidence 覆盖整段且 offset 正确。 |
| QA-004 / 合法标点 | `鸡蛋：2个` 和 `鸡蛋:2个` × A/B 均接受。 |
| 合法数值 | `鸡蛋：1/2个`、`鸡蛋：2-3个`、`鸡蛋：2.5个` 的分数、范围、小数均保留预期规范化值，A/B 最终 Recipe 逐字段一致；`用2口炒锅翻炒2.5分钟` 两路时长均为 150 秒且锅需求 2。 |
| 基础契约 | 现有测试覆盖配对 A/B Recipe、only-name 资料不足、缺失/未知/估计/明示区分、证据 offset、引用与环、资源重复占用、holds 和 continuous_groups。QA 额外直接读取配对示例并比较两路转换后的完整 Recipe；两份导出 Schema 与 only-name 示例均可解析。 |

## 验证命令

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t07_output_contract.py finetuning/tests/test_output_contract.py
→ 77 passed in 1.19s。

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests --tb=no
→ 223 passed in 4.95s；包含 T02 独立回归，T02 另案报告。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests
→ All checks passed!。

使用现有 t07_pair.json 的 source、DirectOutput 和 LayeredOutput 调用 convert_direct/convert_layered，比较 model_dump(mode="json")；读取两份 schemas/*.json 与 t07_name_only.json
→ 配对 Recipe 一致，三个 JSON 文件均可解析。
```

本轮未用真实模型输出、教师标注或人工金标准验证复杂依赖与连续操作的业务真实性；该项留给 T09/T10。未评估训练效果、付费 API 或 CPU 性能。
