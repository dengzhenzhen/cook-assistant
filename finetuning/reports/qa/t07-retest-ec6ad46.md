# T07 第三次独立复测：ec6ad46

- 日期：2026-11-18；DEV 修复 `11a25fc` 精确 cherry-pick 为 QA `ec6ad46`。
- 基线：初验 `T07-QA-001/002`、前次复测 `T07-QA-003`；T04 已单独通过。
- 结论：**T07-QA-001～003 已修复；新发现冒号标签正例回归，T07 仍未通过**。

## 已通过范围

- 原文“鸡蛋12个”不能声称 2，步骤“翻炒2分钟”不能充当两口炒锅证据；A/B 均通过。
- 跨句资源数量证据使用 `。`、`.`、中英文分号、换行、Unicode 行/段分隔、NEL、中英文逗号、中英文感叹号和问号，14 种分隔符 × A/B 均拒绝把前句两口锅归给后句翻炒任务。
- “用2口炒锅翻炒2分钟”合法正例 A/B 均接受；“用2口炒锅翻炒2.5分钟”合法正例 A/B 最终 Recipe 一致，任务时长 150 秒、炒锅需求 2。
- UUID、依赖/环、资源枚举、holds、continuous groups、缺时长与 only-name 的既有测试继续通过。

## 新缺陷

### T07-QA-004：明示食材量前的冒号被分句器切断

- 任务 / commit / 严重度 / 状态：T07 / `11a25fc` / 中 / 开放。
- 复现：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t07_output_contract.py -k label_separator`。仅将合成原文“鸡蛋2个”改为“鸡蛋：2个”或“鸡蛋:2个”，所有证据 offset 重新对齐，输出仍为数量 2、单位 个。
- 预期：常见食材列表格式中，冒号前的名称与冒号后的数量属于同一明示字段；A/B 应转换成功。
- 实际 / 日志：中英文冒号 × A/B 共四项失败，均抛 `ValueError: quantity is not supported by cited source`。`_ingredient_quantity_supported` 的局部模式允许 `[:：]?`，但新版 `_evidence_clauses` 先按所有 Unicode `Po` 标点切分，冒号两侧无法再被同一匹配看到。
- 建议：在分句时保留“食材名:数量单位”的标签分隔，或先在原引文匹配这种局部结构，再对跨句证据做切分；继续防止把另一句数字借给本食材。

## 验证命令

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t07_output_contract.py --tb=no
→ 4 failed, 35 passed；失败仅 T07-QA-004 四个 A/B 正例。

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests --tb=no
→ 4 failed, 207 passed in 5.48s。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests
→ All checks passed!。
```

本轮仅验收 T07 的字段依据与 A/B 转换；T09 的复杂隐含依赖及连续操作语义、真实模型输出、付费 API 和 CPU 性能均未在此宣称通过。
