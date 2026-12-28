# T08 单提供商配对执行独立 QA

固定 DEV 提交 `80d76421c278a7c500b3422a0ffe743521c5d770`，QA 工作树取为 `6f0a5d9`。结论：**PASS（离线 CLI 控制流与配对账本契约）**，本轮无新缺陷。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --tb=short finetuning/tests/test_paired_experiment.py finetuning/tests/qa/test_t08_paired_runner_qa.py` → **21 passed，0 failed，0 xfail**。Ruff 0.14.5 检查脚本、配对模块、DEV 与 QA 测试 → **All checks passed**。

独立 QA 使用自编 100 例和离线替身验证：

- CLI `--provider ollama --execute` 不需要 `--allow-paid`，没有读取 `COOK_DEEPSEEK_API_KEY`，只创建 Ollama 客户端；DeepSeek 提供商未被创建或调用。选择 `--provider deepseek` 且不带 `--allow-paid` 时在客户端创建前退出。
- 本地一侧先完成 100 条，DeepSeek 一侧保持 100 条 pending；重跑本地一侧不重复调用。后续另一侧完成后，双方共享同一 manifest 与 100 例分母，输入 token、blocked/rejected 和估算费用各归其侧。
- 已完成的未选中一侧若仅改写 JSON 导出中的 token，后续另一侧的运行在新调用前拒绝。此前修复的 T06 证明拒绝、SQLite 权威行、导出中断恢复与预算耗尽分类继续通过。

## 边界

QA 的 CLI 执行测试替换了网络客户端和证据预检，专用于验证提供商选择与付费许可控制流；完整真实签署证明的 100 例准备由 MAIN 另行提供。QA 没有启动模型或付费 API，也没有把模拟 blocked 结果视为教师质量或实际成本证据。
