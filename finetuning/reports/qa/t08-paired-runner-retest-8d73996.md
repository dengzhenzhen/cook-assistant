# T08 配对运行器修复独立复测

固定 DEV 修复提交 `8d739960f654af2339bb1663820cd977734a04f6`，QA 工作树取为 `0dfdc3f`。保留原 [FAILED 报告](t08-paired-runner-08f016c.md) 作为历史证据。本次结论：**PASS（离线工具与恢复契约）**；T08-PAIR-QA-001/002 均关闭。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --tb=short finetuning/tests/test_paired_experiment.py finetuning/tests/qa/test_t08_paired_runner_qa.py` → **16 passed，0 failed，0 xfail**。Ruff 0.14.5 检查配对运行器、CLI、DEV 测试及 QA 测试 → **All checks passed**。

- **T08-PAIR-QA-001 CLOSED：** 把伪造 `format_version` 的证明和它的正确 SHA-256 写入 100 例计划，加载阶段现在拒绝。结构看似合法但无真实 T06 签署/来源材料的证明，在 `verify_calibrated_cases` 中由现有 T06 校验拒绝。CLI 将两家证明与 100 例来源逐条核验放在准备分支与客户端构造之前。QA 未实际运行带真实签署材料的 100 例 CLI；该部分的真实材料执行记录由 DEV/MAIN 单独提供。
- **T08-PAIR-QA-002 CLOSED：** 保留 `case_key`，只把已导出的 rejected 改 candidate、成本 0.01 改 999999，`summary()` 现在拒绝。SQLite 权威行先落盘后 JSON 投影；模拟投影写入中断后重启，文件由 SQLite 恢复，已完成样本不再调用 provider。
- **其他回归：** 无网络 `prepare()` 仍是两家各 100 分母、0 已记录；运行中断后已保存成对结果不重复；明确 `budget_exhausted` 归 blocked，普通验证错误归 rejected，未产生尝试时 token 与金额保持零。

## 边界

所有 QA 调用使用自编夹具与本地 callback，没有真实 HTTP、付费调用或模型下载。T06 签署记录是项目的证据格式及引用核验，未声称具备独立于文件系统的密码学身份认证。SQLite 行 SHA-256 与 JSON 对照能发现单文件改写或意外损坏；拥有同时改写 SQLite 内容及其哈希权限的攻击者不在本轮证明范围。真实账单及 100 例模型质量仍待实测。
