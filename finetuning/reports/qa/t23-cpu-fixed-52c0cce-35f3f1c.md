# T23 0.8B 目标 CPU 两项门槛复测

- 固定 DEV `52c0cce409a07c3fe3fc95c1beb03026b2444fca` 与 `35f3f1c6a3c9b868b9c42065fbe45e2b081eb5a6`；独立 QA cherry-pick `c01daa4`、`76c0362`。只测自编离线消费器与邻近 T18；没有目标 CPU 运行、真实训练/Gold 或量化候选。
- **T23-CPU-QA-001（P1，CLOSED，工具门）**：原 manifest 完全缺 `adapter_to_merged_approval` 和 `merged_to_f16_approval` 但量化后报告齐全的 strict xfail 已转普通拒绝断言。目标预检现在要求选择中的两组 conversion report/approval 路径和 SHA、用 T23 `_approval()` 重算原阶段快照，并与 export manifest 的两份批准证明相等。自编完整格式正例能通过；修改合并前 report 文件、保持后段量化报告不变会拒绝。自编 `_approval` 注入仅验证消费接线，真实人工批准仍未验证。
- **T23-CPU-QA-002（P1，CLOSED，工具重放）**：原两病例 `short`/`long` 工作量的 600 个 raw 全替为 `short`/C1、重算 SHA/汇总/receipt 后，`verify_report()` 现按冻结工作量逐 `case × profile × phase × concurrency` 校验并拒绝，不能以总 600 次掩盖缺 `long` 或 C2/C4。合法自编全部 cell 数通过；改一条已计划 prompt 或预热 ID 仍拒绝。生产 `run()` 发布目标 receipt 前也执行同一计划校验。

## 独立命令和范围

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t23_cpu_gate.py finetuning/tests/test_t23_cpu.py finetuning/tests/test_t18_benchmark.py finetuning/tests/test_t18_measure.py finetuning/tests/test_t18_rag.py finetuning/tests/qa/test_t18_executor_qa.py finetuning/tests/qa/test_t18_measure_qa.py` → **49 passed**。Ruff 检变更业务、脚本、DEV/QA 测试 → **All checks passed**；`git diff --check` 通过。RAG 候选无单独同工作量检索报告拒绝、最终量化 report 改动拒绝、T18 旧测量/回放回归保持通过。

此结论只关闭上述两项工具缺陷。0.8B 正式量化质量、目标主机硬预算和 ≥30 次真实长度桶/并发结果、与 0.6B 的同主机配对结论仍 **NOT_RUN / BLOCKED**；自编批准与 raw 不是目标性能证据。
