# T23 双模型 CPU/成本比较首验：`26817d7`

- 固定 DEV `26817d7cebd8f1a7dc5e883b80f4e11ad9f4c306`，独立 QA cherry-pick `1167e0c`。只用自编文件和离线消费器注入；未运行真实模型、目标 CPU、训练或付费调用。DEV 的两例自编测试和 T19/T23 邻近测试均非真实容量或成本证据。
- 新比较器分别调用 T18 严格 0.6B `verify_target_report()` 和 T23 0.8B `verify_report()`，核同 Gold hash、route、workload SHA、profile/timeout、目标硬件及每组样本数，再用 T19 对账训练估算和共享 API。输出不选赢家，deployment cash、每自动成功请求现金为 `None`，训练 rental 明确为估算，边界声明诚实。外部实际资源/审核仍缺。

## T23-CAPACITY-QA-001（P1，OPEN）：同一路线两 pilot 未绑定同一冻结审批

- 复现：使用已有 QA 四份完整**自编格式** pilot 产生严格 0.6B direct 和 0.8B direct，两份真实 `verify_real_pilot_artifacts()` 均能验证 adapter、曲线、重载与热账本。将 0.8B pilot 的 `preflight.comparison_budget_identity` 改为另一个审批，重算其 preflight SHA、热账本绑定、pilot 文件 SHA，并更新 0.8B export manifest 的 `adapter.pilot_manifest_sha256`。export 还保留实际生产字段 `matrix.approval_sha256` 指向原审批。隔离本轮无真实目标 CPU 的两个报告验证器及 T19 成本后，`t23_capacity.compare()` 仍返回 `REVIEW_REQUIRED_NO_WINNER`；`--runxfail` 确认预期拒绝未发生。
- 代码只将每个 export adapter SHA 与各自 pilot 结构对齐，不核两份 pilot 的 `comparison_budget_identity/version/sha256` 与 0.8B export `matrix.approval_sha256`、T23 四路线 receipt 同属一次冻结比较。应复用已实现的 T23 `_verified_trials()`/其 `trial_evidence` 链或等效完整审批验证，不能把两份局部有效的独立试验称为同预算公平比较。

## T23-CAPACITY-QA-002（P1，OPEN）：两个 CPU 报告可使用不同 llama-server 二进制

- 复现：两个自编已验证报告硬件、workload、profile、T01 预算和 llama.cpp revision 相同，仅把 0.8B 报告的 `config.server_sha256` 与顶层 `server_sha256` 改为另一个 64 位 SHA；比较仍返回 `REVIEW_REQUIRED_NO_WINNER`，`--runxfail` 确认未拒绝。当前逐报告验证可各自接受同源 revision 的不同构建，但比较器的同环境检查没有比 `server_sha256`（也未显式比对应配置的 `llama_cpp_revision`）。T23 §4 的同 CPU/配置性能对照需要实际服务二进制一致或披露为不可比，不能把后端差异归因于模型规模。

## 本轮结果与限制

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t23_capacity_pair.py finetuning/tests/test_t23_capacity.py finetuning/tests/test_t23_cpu.py finetuning/tests/test_cost_ledger.py finetuning/tests/qa/test_t23_cpu_gate.py finetuning/tests/qa/test_t19_cost_ledger_qa.py` → **40 passed、2 strict xfailed**。两条反例分别以 `--runxfail` 跑出“DID NOT RAISE ValueError”；Ruff 检新业务/脚本/DEV/QA 测试 → **All checks passed**；`git diff --check` 通过。正向自编结构证实报告维持现金未知与无赢家，但没有真实服务或 T19 发票。

真实两模型同机 ≥30 次主要桶、Gold 质量、四份训练审批、部署现金/能耗/折旧、每有效已审样本和每自动成功请求成本仍 **NOT_RUN / BLOCKED**。这两项开放 P1 使比较工具尚不能验收。
