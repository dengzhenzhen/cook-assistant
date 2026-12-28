# T04 独立复测：b58c007

- 日期：2026-11-18；DEV 修复 `cf91181` 精确 cherry-pick 为 QA `b58c007`。
- 基线：初验 QA 报告 `t04-ce21b3a.md`、失败证据提交 `b601b4d`。
- 结论：**T04 验收通过**。原 `T04-QA-001/002` 均已修复；未把 T07 的独立失败计入 T04。

## 复测结果

- `T04-QA-001`：删去“奥尔良烤翅/烤箱版”和“豉汁蒸排骨/提前腌制版”两条等价种子。QA 直接读取 CSV，确认所有种子在规范名、方法、目标设备、主食材和非版本难例标签组成的检索签名上均唯一；生成器也新增相同签名拒绝规则。现有 532 条种子、514 个规范化菜名、16 个多版本组。
- `T04-QA-002`：蒸米饭蒸锅版的 `泡发` 改为 `浸泡`，煲仔饭、红豆薏米粥也按同一语义调整。`COVERAGE.md` 明确区分干货复水与米豆浸水；独立从 CSV 重算全部标签计数，与 `coverage.json` 一致，其中泡发 12、浸泡 4。
- 七方法层均有 73～81 条；黄焖鸡和蒸米饭各三版本的 seed ID、三种设备与挑战清单一致。已抓正文和有效菜谱样本都为 0，种子未被算作真实菜谱。稀缺设备、地域和难例补采清单仍在 `COVERAGE.md`。
- 逐层查阅菜名，未见数字编号或测试占位名；本轮未逐条检索验证网页命中。

## 验证命令

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t04_catalog.py finetuning/tests/test_name_catalog.py
→ 6 passed in 0.11s。

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests --ignore=finetuning/tests/qa/test_t07_output_contract.py
→ 158 passed in 4.29s；仅排除另案 T07 失败测试。

python3 finetuning/scripts/build_name_catalog.py --check
→ 连续两次输出 532 seeds; 514 unique names，均 exit 0；CSV/JSON 的 SHA-256 前后不变。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests
→ All checks passed!。
```

本验收证明种子清单及元数据的内部一致性和可复现性，不证明每个名称已有可授权、可抓取的完整正文；真实来源检索、质量、许可及样本审核留待 T05 以后。
