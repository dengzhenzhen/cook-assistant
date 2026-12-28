# T23-CAPACITY-QA-002 定向复测：`1ba1df2`

- 固定 DEV `1ba1df252e513ddc40dd88e4fe31166105f3a24b`，独立 QA cherry-pick `6ebb2b3`。只用自编已验证报告和完整格式 pilot；未运行目标 CPU、训练或真实 T19 现金对账。
- **QA-002（P1，CLOSED，工具比较门）**：原“同主机、同 workload、不同 `llama-server` SHA”strict xfail 撤掉后正常拒绝；新增不同 `llama_cpp_revision` 的独立负例也拒绝。比较器在同机/同配置比较中显式要求两模型 `server_sha256` 与 `llama_cpp_revision` 相同。自编正例保持无赢家、deployment cash 与每自动成功请求现金为 `None`。
- **QA-001（P1，OPEN）**：两份 pilot 分属不同冻结比较审批的原 strict xfail仍失败；本提交未改共享审批/四试验资格链。完整四 pilot 证据夹具已经可复用 `qa/test_t23_paired_trials.py::_four_declared_pilots`，下一固定版应验证其 approval/receipt 与两个导出所选 route 一致，而非仅各自 adapter 文件有效。

命令：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t23_capacity_pair.py finetuning/tests/test_t23_capacity.py` → **6 passed、1 strict xfailed**；Ruff 检相关业务与测试 → **All checks passed**；`git diff --check` 通过。此为局部复测，完整双模型实际容量/费用仍 **NOT_RUN / BLOCKED**。
