# 切分与打包工具组件集成验证

- 被测主分支：`fab4d29`；DEV 最终版本 `5188e9e`，独立 QA `3c72555`。T11 工具组件通过，真实数据发布仍 BLOCKED。
- 后端回归：`PYTHONPATH=backend timeout 240 .venv/bin/python -m pytest -q backend/tests --junitxml=finetuning/artifacts/qa-backend-fab4d29.xml` → exit 0，102 passed，22.26s，1 条既有 Starlette/httpx 弃用警告。
- 微调全回归：`PYTHONPATH=backend:finetuning/src timeout 240 /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests --junitxml=finetuning/artifacts/qa-finetuning-fab4d29.xml` → exit 0，463 passed，50.09s，无 skipped/xfail。
- 合计 **565 passed**。两套环境分别使用已有后端依赖和固定微调依赖；主环境没有 Transformers，微调环境没有 FastAPI，没有临时混装或跳过真实 tokenizer 测试。
- Ruff：`/tmp/recipe-distillation-dev/finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。
- T11-QA-001～007 全关闭。独立 QA 的 80 项定向回归、真实固定 tokenizer 和合成实际 pack 串联，见 `qa/t11-final-retest-5188e9e.md`。Schema 已进入实际 teacher/student 请求且绑定版本/哈希；source-free 别名隔离、完整 Gold/exclusion 绑定、来源与用户模式兼容性均有回归。
- 合成 pack 的人审、校准、数量前置被明确模拟，只证明串联、确定性与失败保护。真实 Gold、校准、2,000 条训练集、完整质量/长度分布、真实 RAG 消费端和模型基线仍 NOT_RUN；不以本报告解锁真实训练。
- 用户既有主分支改动保留，未加入本项目提交。

- 后续QA路径可移植修复：QA `aed9eb3` → MAIN `9b94dc0`。设置 `COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b`，在主分支对 `test_pinned_real_qwen_tokenizer_and_non_thinking_lengths` 和 `test_synthetic_pack_wiring_writes_bound_manifest_and_refuses_gold_leak` 实际复跑 → 2 passed，8.62s。只改资源路径选择，未重复无关回归；默认使用当前checkout的固定模型目录，缺资源如实skip。
