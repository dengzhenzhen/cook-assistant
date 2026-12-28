# T03 修复复测：d71e793

- 日期：2026-11-18；被测 DEV commit `d71e7939d26aad88053031638951ba5053238889`，精确 cherry-pick 为 QA `e204398`；前置原 T03 提交 `52e2536`。
- 结论：**FAILED**。原 T03-QA-001/002/003 复现已消除，新增通用 token 敏感键漏检与布尔型 manifest 计数两项。首次失败证据保留在 `t03-52e2536.md`。
- 合成样例仅验证格式与哈希：manifest 中 `synthetic: true`、`training_eligible: false`；不作为真实审核训练数据或金标准。

## 执行与通过项

```text
工作目录：/tmp/recipe-distillation-qa
命令：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t03_data_store.py finetuning/tests/test_data_store.py
结果：2 failed, 36 passed in 2.73s；exit 1
失败：test_manifest_structure_count_hash_and_schema_are_checked[boolean_count]
      test_nested_and_camel_case_secret_keys_are_rejected[secret_location2]

先前较窄的回归（新增这两种输入前）：36 passed in 2.48s；exit 0
样例脚本：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_snapshot.py finetuning/examples/t03_synthetic/sample-v1
结果：verified sample-v1: 5 layer records；exit 0
```

已通过：幂等/来源新版本、失败重试、数据追溯、重导出记录数与哈希一致、已发布快照不可覆盖、父版本 `../` 拒绝、外部 manifest 文件名拒绝、父目录与 manifest symlink 拒绝、快照目录/manifest/层文件 symlink 拒绝、五层集合缺失/额外拒绝、负数与错误计数、错误 SHA256、manifest schema 错误、层记录在重算哈希后的错误 schema/layer 均拒绝。原三个缺陷的直接回归全部通过。

## 缺陷状态

- T03-QA-001 / T03 / `52e2536` / P1：`accessToken` 嵌套键修复验证通过；**特定复现已关闭**。通用 `session_token` 漏检另记 T03-QA-004。
- T03-QA-002 / T03 / `52e2536` / P2：父版本越界与父目录 symlink 已拒绝；**CLOSED**。
- T03-QA-003 / T03 / `52e2536` / P1：manifest 外部文件名与文件 symlink 已拒绝；**CLOSED**。

### T03-QA-004：通用 token 敏感键可导出

- 任务 / commit：T03 / `d71e7939d26aad88053031638951ba5053238889`；严重程度：P1；状态：OPEN。
- 复现：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t03_data_store.py::test_nested_and_camel_case_secret_keys_are_rejected`；输入配置 `{'outer': {'session_token': 'qa-secret-marker'}}`。
- 预期：常见 `*_token` 敏感键在任意嵌套层均拒绝，不进入 manifest。
- 实际：`export_snapshot` 成功；失败日志 `Failed: DID NOT RAISE ValueError`，用例 `secret_location2`。修复后的归一化敏感名列表有 `accesstoken` 等特定前缀，但未覆盖 `sessiontoken`。
- 建议：对归一化键名按敏感 token 词素/边界识别，覆盖 `session_token`、`id_token` 等；对嵌套配置和样例标签作回归。

### T03-QA-005：布尔型 manifest 计数被接受

- 任务 / commit：T03 / `d71e7939d26aad88053031638951ba5053238889`；严重程度：P3；状态：OPEN。
- 复现：运行 `PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t03_data_store.py::test_manifest_structure_count_hash_and_schema_are_checked`；在空快照 manifest 把 `raw.jsonl.count` 改为 JSON `false`。
- 预期：计数必须是非负整数；JSON 布尔值不是有效记录数。
- 实际：验证通过；失败日志 `Failed: DID NOT RAISE ValueError`，用例 `boolean_count`。Python 的 `bool` 是 `int` 子类，且 `False == 0`。
- 建议：使用精确整数类型检查，例如 `type(count) is int`，再比较行数。

## 未覆盖边界

本轮没有测试并发导出竞争、文件系统管理员恶意修改后的可信签名、真实版权来源、教师标签语义、人工审核真实性或无泄漏切分；后几项分别由后续任务负责。Ruff lint 仍 `NOT RUN`。没有安装模型、训练或调用付费 API。
