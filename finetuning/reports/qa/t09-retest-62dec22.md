# T09 来源绑定与逐条隔离独立复测：DEV 62dec22

- 日期：2026-11-18；固定实现 DEV `4726419`（QA `06dc248`）加修复 DEV `62dec22`（QA `b4f1779`）。
- 结论：**T09-QA-001/002 CLOSED**，工具合成局部 QA 通过；T09 整项仍 **BLOCKED**，因为真实教师候选的误拒率和来源质量没有样本证据。无真实 API/模型。

| 缺陷 | 复测结果 |
| --- | --- |
| QA-001：候选来源错配 | 独立改坏 `source_id`、`source_version`、`raw_hash`、`clean_hash` 任一字段，队列逐行给出 `label_invalid`、`quarantine`、`candidate_source_mismatch`，保留 DB 的实际 source ID/version。 |
| QA-002：未知候选版本被跳过 | `candidate_version=unknown-version` 现在计入 `candidate_count=1`，进入 quarantine，错误码 `candidate_version_unsupported`。labeled payload 的 label 非 dict 时也计数并以 `candidate_format_invalid` 隔离。 |

正常 T07 direct/layered 候选进入人工复核，标签不自动 reviewed、不获得训练资格；错误原文哈希隔离，输出错误码及新版本重跑内容稳定，原版本不可覆盖，SQLite 只读。资源不足仍只记 `insufficient_resources`，不认定标签无效；两项备料可并行，连续组开始前等待全部外部备料，提升外部依赖成环被拒绝。DEV 合成用例的否定、跨操作数字、依赖方向、连续组操作依据、未知引用和资源双占一并回归通过。

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t09_semantic.py finetuning/tests/test_semantic_validation.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/test_teacher.py --tb=short
→ 74 passed in 5.73s。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src/recipe_distillation/semantic_validation.py finetuning/scripts/validate_candidates.py finetuning/src/recipe_distillation/teacher.py finetuning/tests/test_semantic_validation.py finetuning/tests/test_teacher.py finetuning/tests/qa/test_t09_semantic.py finetuning/tests/qa/test_t08_teacher.py
→ All checks passed!。
```

所有案例均为自编或固定 T07 示例；尚无真实教师候选逐条核对，也无人工误拒率估计，不能用合成测试推断生产数据质量。
