# T04：菜名目录与覆盖矩阵

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：已验收（T04搜索目录；真实正文和有效样本均为0）。
- 范围：首版。
- 前置任务：[T01](./scope-contract.md)、[T03](./data-schema.md)。
- 负责人：DEV；开始日期：2026-11-18；目录版本：1.0。

## 任务描述

准备 500～1,000 个搜索种子，避免训练集被少量热门炒菜占据。

## 实现方案细节

1. 为菜名记录别名、主要食材、烹饪方法、地域/版本和目标设备；保留同名不同做法。
2. 按炒、炖、蒸、煮、烤、凉拌、主食分层，标记泡发、腌制、预热、连续热锅等难例。
3. 分别统计菜名数、原文数、有效样本数，不把同一原文的增强版本算成独立来源。

## 交付物

- 菜名种子清单。
- 覆盖矩阵与补采清单。

## 验收准则

- [x] DEV 自检：532 条种子，514 个规范化菜名；别名碰撞检查及七方法层计数完成。
- [x] DEV 自检：七方法层均有样例，稀缺设备、地域和难例有补采清单。
- [x] DEV 自检：黄焖鸡与蒸米饭各三版本列入独立挑战清单。
- [x] DEV 自检：实际命令、结果、产物及限制见下；独立 QA 尚未完成。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；QA 尚未验收。
- 配置及数据版本：人工策展种子目录 1.0；无抓取正文和训练数据。
- 验证命令与结果：`python3 finetuning/scripts/build_name_catalog.py` → 532 seeds、514 unique names，exit 0；`python3 finetuning/scripts/build_name_catalog.py --check` → 生成文件与策展输入一致，exit 0；`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_name_catalog.py` → 3 passed；`UV_CACHE_DIR=finetuning/cache/uv UV_TOOL_DIR=finetuning/cache/tools UV_TOOL_BIN_DIR=finetuning/cache/bin uvx --offline --from ruff==0.14.5 ruff check finetuning/scripts/build_name_catalog.py finetuning/tests/test_name_catalog.py` → All checks passed。QA 对等价版本和泡发标签提出问题后，DEV 删除两条等价版本，并区分干货泡发与米豆浸泡；上述结果以修订后文件为准。
- 产物链接：[种子 CSV](../../../finetuning/catalog/seeds.csv)、[策展原表](../../../finetuning/catalog/seeds_source.txt)、[别名及补充标签](../../../finetuning/catalog/name_metadata.json)、[覆盖计数](../../../finetuning/catalog/coverage.json)、[矩阵与补采清单](../../../finetuning/catalog/COVERAGE.md)、[生成器](../../../finetuning/scripts/build_name_catalog.py)、[测试](../../../finetuning/tests/test_name_catalog.py)。
- 已知限制与后续动作：这些是可用于检索的人工候选菜名，尚未逐条搜索验证来源与使用许可；菜名不代表已取得菜谱正文，更不能作为训练答案。T05 采集时应检查检索命中、来源和内容；T06/T10/T11 再做去重、审核与挑战集隔离。地域 `未限定` 占多数，需按补采清单扩大来源覆盖。

## 最终验收记录

- 状态：已验收（T04搜索目录；真实正文和有效样本均为0）。
- 结果：532条种子、514个规范化菜名、16个多版本组；七方法73～81条，黄焖鸡与蒸米饭各三设备版本；T04专属6 passed，排除另案T07的回归158 passed，Ruff通过，两次--check哈希不变。
- 证据：[独立复测报告](../../../finetuning/reports/qa/t04-retest-b58c007.md)。T04-QA-001/002关闭，保留历史失败报告。
- 限制：本目录是搜索规划，无已采集正文或有效训练样本；不将种子计为独立来源。日期：2026-11-18。
