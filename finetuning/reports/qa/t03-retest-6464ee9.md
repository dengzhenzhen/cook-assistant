# T03 最终独立验收：6464ee9

- 日期：2026-11-18；被测 DEV commit `6464ee9`，精确 cherry-pick 为 QA `9c96540`；前置 DEV 提交依次包含 `52e2536`、`d71e793`、`cb49b56`。未测试 DEV 未提交的 T07 工作区。
- 结论：**PASSED，限 T03 数据存储工具与自编样例契约**。T03-QA-001～006 的具体复现均已通过并关闭。历史失败报告继续保留，不回写为通过。
- 合成样例的 `synthetic: true`、`training_eligible: false` 是硬边界；不将其计为真实人工审核、训练或金标准数据。

## 验收证据

| T03 准则 | 结果 | 独立证据 |
| --- | --- | --- |
| 任一训练记录可追溯 | PASS | 自编测试记录的 `task_id`、模式、来源 ID/版本、原文与 SHA256、pipeline、教师提示版本及审核决定可由各层快照还原；样例五层验证通过。 |
| 重复导入、失败/重试状态 | PASS | 同原文重复导入与同配置任务创建幂等；原文变化形成新版本；中断恢复、错误码与尝试次数在重启后可查询，超出重试预算不会再次领取。 |
| 快照重导一致、不可覆盖 | PASS | 同状态导出两个版本的五层记录数、哈希及总记录数一致；已存在版本拒绝覆盖。 |
| 凭证与路径边界 | PASS | 常见凭证键的驼峰、蛇形、连字符、全小写拼接和嵌套形式拒绝进入配置、标签及 URL 查询键；Bearer/API key 样式文本拒绝。父版本越界、父目录/manifest/层文件 symlink、manifest 外部文件名拒绝。 |
| manifest 结构与内容 | PASS | 固定五层文件集合；每层计数要求严格非负整数，`total_records` 等于五层和；SHA256、schema 版本与逐行层名在重新计算哈希后仍校验。 |
| 实际命令与未完成项 | PASS | 命令、结果与限制记录如下；未将合成样例或 lint 记为真实训练验收。 |

```text
工作目录：/tmp/recipe-distillation-qa
命令：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa finetuning/tests/test_contract.py finetuning/tests/test_data_store.py
结果：136 passed in 5.20s；exit 0

命令：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_snapshot.py finetuning/examples/t03_synthetic/sample-v1
结果：verified sample-v1: 5 layer records；exit 0

命令：UV_CACHE_DIR=/tmp/recipe-distillation-qa-uv-cache uv lock --project finetuning --python /root/cook-assistant/.venv/bin/python --check --offline
结果：Resolved 92 packages；exit 0
```

独立凭证矩阵覆盖 `apiKey`/`api_key`、`accessToken`/`access_token`/`ACCESS-TOKEN`/`accesstoken`、`session_token`、`clientsecret`、`privateKey` 及 URL 查询键；无特征随机字符串无法由启发式规则保证识别，T03 不作此承诺。允许明确安全的 `token_count`、`tokenizer_version` 元数据键。

## 缺陷状态与未覆盖边界

- T03-QA-001 / P1：`accessToken` 嵌套键；**CLOSED**。
- T03-QA-002 / P2：父版本 `../` 路径；**CLOSED**。
- T03-QA-003 / P1：manifest 外部文件路径；**CLOSED**。
- T03-QA-004 / P1：`session_token` 漏检；**CLOSED**。
- T03-QA-005 / P3：布尔型计数；**CLOSED**。
- T03-QA-006 / P1：`accesstoken`、`clientsecret` 全小写拼接；**CLOSED**，修复 commit `6464ee9`。

本轮未运行 Ruff lint、真实采集/教师接口、人工审核真实性、无泄漏切分、训练或模型推理。`recover_running()` 的安全前提是没有活跃工作进程。快照哈希验证不能提供对文件系统管理员恶意改写的签名保证；这不影响 T03 已约定的可追溯和重导一致性验收。T02 的模型/adapter/GGUF CPU 兼容性仍另为 `NOT RUN`。
