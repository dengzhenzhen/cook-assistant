# T23 双模型容量/成本比较独立复测：`a636488`

- 固定 DEV `a636488c2aec09903b123c60aa5c0088dc38032f`（含 `1ba1df2`），独立 QA cherry-pick `cd99391`。仅使用自编四路线 pilot 与模拟 CPU/成本输入；未执行训练、正式 CPU 压测或真实费用对账。
- **T23-CAPACITY-QA-001（P1，CLOSED，工具门）**：四 pilot 的冻结审批与 receipt 经真实 `t23_matrix._verified_trials` 和 `verify_real_pilot_artifacts` 重验。原跨审批反例已撤 strict xfail，修改 0.8B 所选 pilot 的审批身份后，即使同步更新 preflight、热账本和导出 pilot SHA，仍拒绝。损坏未选的 0.8B layered 训练曲线、篡改任一所选 direct receipt、改动已保存矩阵报告也分别拒绝。完整格式自编正例可通过并保持 `winner=None`。
- **T23-CAPACITY-QA-002（P1，CLOSED，工具门）**：不同 `llama-server` 二进制 SHA 与 `llama_cpp_revision` 均拒绝；同版本自编正例维持 deployment cash 与每自动成功请求现金未知（`None`）。

验证：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t23_capacity_pair.py finetuning/tests/test_t23_capacity.py finetuning/tests/qa/test_t23_paired_trials.py finetuning/tests/test_t23_matrix.py` → **23 passed**；锁定 Ruff 检 `test_t23_capacity_pair.py` 与 `t23_capacity.py` → **All checks passed**；`git diff --check` 通过。

范围：四试验与 adapter/receipt 校验运行了真实工具代码；四组 T16 比较函数因缺实际 Gold 和评测产物，由夹具动态调用真实 `_verified_trials`，而 CPU 报告验证及 T19 对账仍用模拟返回。自编证据只能验证工具门，不能证明真实审批、正式双模型容量/成本或选择结果。上述正式结果 **NOT_RUN / BLOCKED**。
