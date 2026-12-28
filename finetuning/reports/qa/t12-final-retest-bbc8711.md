# T12 原模型基线输入策略独立终验：DEV bbc8711

- 日期：2026-11-19；固定版本 DEV `e56eafe`、`08129c8`、`bbc8711`；最后一版在 QA 树为 `633c44b`。
- 结论：**T12-QA-001～004 全部 CLOSED，工具局部 PASS；T12 整项仍 BLOCKED。**真人 Gold 0，真实本地原模型 A/B 基线 0。

## QA-004 与最终回归

- `run_baseline()` 的固定 CLI 配置使用 `input_policy=request_only_base`。用自编 T10 格式的 source-backed `retrieve_by_name` Gold，只有真人 Gold 数量门在测试中模拟；真实 SQLite 来源读取、paired 组装和输出写盘保持原实现。direct/layered runner 捕获的 user JSON 均是菜名请求，`source_text=null`；逐样本文件也不含内部 `_gold_source_text`。Gold 标签仍为 recipe，报告 `N=E=1`、拒答食材 FN=2，两路线 case ID 相同。故输入隔离未通过删样本或删评分真值实现。
- `given_source_diagnostic` 作为单独 helper 策略显式记录在每行；该策略可把完整来源送入诊断请求，但 `BaselineConfig` 拒绝将它作为普通 CLI base 配置，避免混进常规四组消融。全文 `extract_text` 的输入由用户请求 `text` 构造，Gold 来源另外留给内部评分；真实全文样本服务调用仍未运行。
- QA-001 同名重复操作关键边按证据 span 或保守 ID 计漏；QA-002 Schema 合法原始字段在后续证据转换失败时仍计原始实体/数字；QA-003 成功响应缺 usage 有覆盖/缺失统计，均保持严格通过。原始/最终、空分母、拒答 FN、单位时长、mode/class 切片、95% 区间、同查询不同来源 case ID、本地 MockTransport timeout/usage/raw 和缺 Gold CLI 前置保护的目标回归均通过。
- 无依据新增仍是 `unsupported_assertions_proxy`，不是逐项人审 source-support 事实；accepted correctness 与关键边真人签收还未执行。Gold `_gold_source_text` 只在评分内存使用，不写逐样本文件；测试没有调用真实模型或网络。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t12_evaluation.py finetuning/tests/test_evaluation.py --tb=short
→ 27 passed in 3.27s

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t12_evaluation.py finetuning/src/recipe_distillation/evaluation.py finetuning/tests/test_evaluation.py finetuning/scripts/evaluate_baseline.py
→ All checks passed!
```

真实 Gold/外部人审 **0**，原模型 direct/layered 真实输出、token/延迟及真实类别质量 **NOT_RUN**。工具局部通过不代表模型达到 METRICS 门槛。
