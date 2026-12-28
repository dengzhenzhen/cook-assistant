# T11/T08 共享响应 Schema 独立复测：DEV 31bb348

- 日期：2026-11-19；固定 DEV `31bb348`，QA cherry-pick `8c2b597`。仅只读固定本地 Qwen3-0.6B tokenizer 与 Mock/自编 payload，不调用模型或真实 API。
- 结论：**T11-QA-002/P2 CLOSED**。T11 工具整体仍 **FAIL**：QA-003 source-free 打包、QA-004 目录已知别名泄漏、QA-005 Gold/exclusion 来源绑定尚未修。真实 Gold 0、训练包 0，T11 整项 **BLOCKED**。

## QA-002 与邻近契约

- 直接构造 T11 `messages()` 的 direct/layered user JSON，`response_schema_json` 解析后的 `t07_success` 必填字段分别含 `recipe/claims` 与 `name_evidence/servings_state`；路线与输入一致。`t01_non_success` 的状态不含 success，每支 `recipe` 为 null。旧路线名无字段说明的两条 xfail 已撤为普通断言。
- T08 `_user_prompt()` 的 `REQUIRED_OUTPUT_SCHEMA_JSON` 与所选路线 `schema_json(..., include_non_success=False)` 字节一致，只给成功候选 Schema；`prompt_hash()` 在 Schema 文本改变时改变，提示版本为 `t08-1.1`。T08 Mock 请求邻近回归通过。此检查仅证明传入请求的提示，不证明教师会遵循 Schema。
- T11 `SCHEMA_SHA256` 与两路线共享 Schema 哈希一致；静态 `PROMPT_SHA256` 对应版本化 system prompt 加 Schema 哈希。真实固定 tokenizer、非思考聊天模板对新增完整 `messages` 计算 prompt、答案和 total token；`build_examples()` 逐样本记录的 prompt/schema 哈希与常量一致，超长目标进入 oversize 且答案 JSON 内容完整。
- `split_pack.pack()` 写入 manifest 的 prompt/schema 哈希赋值已核对源码；实际 manifest 落盘串联仍被 QA-003 的 source-free `KeyError` 中断，**未宣称路径级通过**。哈希为静态提示/双路线 Schema 版本，不是每条动态用户正文的完整字节哈希；每条动态内容保留在 `messages` 中。

```text
PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t11_pack.py finetuning/tests/test_split_pack.py finetuning/tests/qa/test_t08_teacher.py finetuning/tests/test_teacher.py --tb=short
→ 68 passed, 4 xfailed in 9.12s（剩余 QA-003 1、QA-004 2、QA-005 1）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t11_pack.py finetuning/src/recipe_distillation/response_schema.py finetuning/src/recipe_distillation/training_protocol.py finetuning/src/recipe_distillation/teacher.py finetuning/src/recipe_distillation/split_pack.py finetuning/tests/test_split_pack.py finetuning/tests/test_teacher.py
→ All checks passed!
```

真实原模型基线、真实 2,000 样本、真实提示有效性及跨来源质量均 **NOT_RUN**。
