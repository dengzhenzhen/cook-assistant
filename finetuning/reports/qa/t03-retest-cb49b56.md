# T03 修复复测：cb49b56

- 日期：2026-11-18；被测 DEV commit `cb49b56`，精确 cherry-pick 为 QA `f012b79`；前置 `d71e793`。
- 结论：**FAILED**。T03-QA-004/005 的指定复现与新增 `total_records` 校验通过，但全小写拼接的凭证键仍可写入快照，新增 T03-QA-006。历史失败报告 `t03-52e2536.md`、`t03-retest-d71e793.md` 保留。
- 范围是 T03 存储工具与自编格式样例；样例 `training_eligible: false`，不算真实审核训练数据。

## 执行结果

```text
工作目录：/tmp/recipe-distillation-qa
命令：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t03_data_store.py finetuning/tests/test_data_store.py finetuning/tests/test_contract.py finetuning/tests/qa/test_t01_contract.py finetuning/tests/qa/test_t02_environment.py
结果：2 failed, 123 passed in 3.54s；exit 1
失败：test_nested_and_camel_case_secret_keys_are_rejected[secret_location3]
      test_nested_and_camel_case_secret_keys_are_rejected[secret_location4]
```

通过项：`session_token` 嵌套键被拒绝；`count: false` 被拒绝；manifest `total_records` 等于五层计数和，缺失、布尔、负数、错误数及字符串均被拒绝；同数据不同快照版本的五层 SHA256 与总记录数一致。原 T03-QA-001/002/003、symlink、manifest 文件集合/层 schema、来源幂等、失败重试、不可覆盖、追溯，以及 T01/T02 静态回归仍通过。

## 缺陷状态

- T03-QA-004 / T03 / `d71e793` / P1：`session_token` 复现已修复，**CLOSED**；新形式漏检另记 006。
- T03-QA-005 / T03 / `d71e793` / P3：严格整数计数和 `total_records` 校验通过，**CLOSED**。

### T03-QA-006：全小写拼接凭证键可导出

- 任务 / commit：T03 / `cb49b56`；严重程度：P1；状态：OPEN。
- 最小复现：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t03_data_store.py::test_nested_and_camel_case_secret_keys_are_rejected`。参数中的 `{'outer': {'accesstoken': 'qa-secret-marker'}}` 与 `{'outer': {'clientsecret': 'qa-secret-marker'}}` 分别失败。
- 预期：常见凭证字段不因大小写或分隔形式变化而漏检；导出应拒绝这两个键。
- 实际：`export_snapshot` 成功；两用例日志均为 `Failed: DID NOT RAISE ValueError`。当前 `_sensitive_key` 仅按驼峰/分隔符拆出的词匹配；单个 `accesstoken`、`clientsecret` 词不在敏感词集合。
- 建议：保留词素匹配并对常见拼接凭证名做归一化黑名单，统一用于配置、标签与 URL 查询键；添加两种拼写的回归。

本轮未安装模型、执行训练或调用付费 API。Ruff lint 仍非本次 QA 已执行项。文件系统管理员恶意改写后的可信签名、真实人工审核与无泄漏切分属于后续机制，不以本次 T03 工具测试替代。
