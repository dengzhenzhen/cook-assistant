# T11 固定工具最终独立复测：DEV 5188e9e

- 日期：2026-11-19；固定版本依次为 DEV `69cd5d6`、`8f739d8`、`31bb348`、`82b793f`、`1d44a1e`、`5188e9e`；最后两版在 QA 树为 `7e9ad1d`、`02df54b`。
- 结论：**T11-QA-001～007 均 CLOSED，工具局部 PASS；T11 整项仍 BLOCKED。**所有通过用例只用自编结构数据、固定只读 tokenizer 或内存 Mock，不是有效真人训练数据。

## QA-006/007 最后复测

- QA-006：T10 的 source-backed 身份为 `(source_id,source_version)`，相同 `retrieve_by_name` 请求可以指向两个不同完整来源及做法。300 行自编 Gold/exclusion 对齐、文件 hash 一致时，`_gold_snapshot()` 接受两个相同请求 hash 但不同 source 的行；改成同一 source ID/version 的重复行则拒绝。source-free 的同请求重复仍拒绝。
- QA-007：在中间版 `1d44a1e`，source-backed `SourceRef.mode == TaskRequest.mode` 的新增检查误拒合法全文 Gold。T08 生产者 `TeacherPipeline.run()` 固定以 `RETRIEVE_BY_NAME` 建 teacher task，T10 允许 `extract_text` 审核请求，且只要求全文请求文本等于所引来源 raw。自编 300 行 `extract_text` 请求、`source.mode=retrieve_by_name`、不同来源和匹配 raw/hash 的快照，在中间版严格 xfail；`5188e9e` 移除该无依据相等要求后普通断言通过。真实 T08/T10 人审仍待运行。

此前 QA-001 2,000 不同有效 train 计数、QA-002 direct/layered Schema 提示、QA-003 source-free `pack()` 串联、QA-004 目录已知别名 Gold/跨集合隔离、QA-005 Gold/exclusion 全来源字段绑定均保持通过。同名不同做法的独立 source-backed 样本不会被仅凭菜名一律排除。

合成 `pack()` 烟测只替换外部人审、T06 校准和 2,000 条计数前置；其余用实际 `_gold_snapshot()`、真实本地 Qwen3-0.6B tokenizer、原 `pack()` 和真实文件写入。确认 name-only 非成功样本可进入 train，Gold request 冲突在目标目录建立前阻断；train/排除/manifest 文件 SHA 匹配，review 与 prompt/schema hash 有绑定；同输入在两个新根目录输出逐字节一致，旧版本拒绝覆盖，目标答案未截断而超长分流。**此模拟产物的 `training_eligible` 字段由测试替换前置导致，不具真实训练资格。**

```text
PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t11_pack.py finetuning/tests/test_split_pack.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/test_teacher.py --tb=short
→ 80 passed in 11.17s

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t11_pack.py finetuning/src/recipe_distillation/response_schema.py finetuning/src/recipe_distillation/training_protocol.py finetuning/src/recipe_distillation/teacher.py finetuning/src/recipe_distillation/split_pack.py finetuning/tests/test_split_pack.py finetuning/tests/test_teacher.py
→ All checks passed!
```

真实 T06 人工校准 **0**、真人 Gold **0**、有效 2,000 train **0**；真实类别/跨来源挑战、Gold/RAG 消费者排除、全量 token 分布与模型基线均 **NOT_RUN**。工具只能检查声明与内部一致性，不能认证外部真人身份或标注质量。
