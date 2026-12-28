# T11 固定 69cd5d6 独立初验

- 日期：2026-11-19；DEV `69cd5d6`，QA cherry-pick `15d1beb`。仅用自编数据与只读本地 T02 tokenizer，未读 DEV WIP、未运行模型或联网。
- 结论：工具局部 **FAIL**，T11 整项 **BLOCKED**。真实 Gold 0、T06 人工校准 0、真实训练样本 0；无真实 2,000 训练集和挑战集可验收。

## T11-QA-001 / P2：有效训练样本被无依据收紧为原始样本

原 T11 验收要求“训练集至少 2,000 条通过校验的记录，独立来源数与增强数分别报告”；总方案也称 2,000 条高质量训练样本，未指定全部须原始。固定版 `_coverage_gate()` 只数 `augmented=false`。自编 1,999 条原始、1 条不同 sample ID 的有效增强、类别合计正常 1,000/噪声 400/复杂 300/缺失 200/检索负例 100、非空 validation/test/challenge，实际 2,000 条有效 train，却报 `T11 needs at least 2000 validated original train samples`。README/任务完成记录同步写入了额外限制，不能以实现文档覆盖原验收。QA 用例保留严格 xfail；修复后还须核输入规范化去重、纯尾换行与重复 ID 不得凑数，真实增强须独立校验且来源/增强分别报告。

## T11-QA-002 / P2：学生提示词没有 T07 字段契约

`training_protocol.messages()` 的 system/user 只说“返回 T07 direct/layered JSON”并传路线名，没有 JSON Schema、字段表或示例。用中性中文原文构造消息，direct 模式缺必填 `claims`、`recipe` 字段说明；layered 缺 `name_evidence`、`servings_state` 字段说明。T07 是本项目私有协议，原模型基线和学生推理仅凭路线名无法获得输出形状。DEV T08 教师提示也存在类似简写，但本缺陷针对 T11 共用的训练/未来推理消息协议。QA 两路线严格 xfail；不借没有真实模型基线来推定契约充分。

## 已通过的局部检查

- 同 family 多记录及挑战标记先统一入 challenge，输入顺序不变；source-free 菜名按 request hash 成组。
- source-free Gold 的 request hash 被排除，跨 split 的相同菜名即使 family 不同仍被近重复检查拒绝；已见 GitHub 仓库不能标为未见来源。
- Gold manifest 缺失时，`pack()` 在建立输出目录前失败。正例响应保留 T07，非成功为 T01，不伪造 Recipe（DEV 自编回归）。
- 从只读 `/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b` 加载 pinned revision `c1899de…` 的 **Qwen2TokenizerFast**，校验 tokenizer config/chat template 哈希；`enable_thinking=False` 的 prompt/full-chat token 长度由真实 tokenizer 计算。此路径不加载权重。

```text
PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t11_pack.py finetuning/tests/test_split_pack.py --tb=short
→ 13 passed, 3 xfailed in 4.58s（QA-001 一例、QA-002 两路线）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t11_pack.py finetuning/src/recipe_distillation/split_pack.py finetuning/src/recipe_distillation/training_protocol.py finetuning/tests/test_split_pack.py
→ All checks passed!
```

这里的自编样本只测试门控，不能作为人审训练数据。真实跨来源、真人 Gold 排除、2,000 条分布、重包确定性、目标不截断的全量长度分布及后续 RAG 执行排除仍未运行。
