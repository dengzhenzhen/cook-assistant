# 来源审计与RAG路由集成验证

- 被测主分支：`db63ab4`；T12来源审计DEV `e0bbc7d` / QA `3210b3e`，T14路由DEV `8226493` / QA `7e23f15`。
- 后端命令：`PYTHONPATH=backend timeout 240 .venv/bin/python -m pytest -q backend/tests --junitxml=finetuning/artifacts/qa-backend-db63ab4.xml` → exit 0，102 passed，17.72s，1条既有Starlette/httpx弃用警告。
- 微调命令：`COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src timeout 240 /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests --junitxml=finetuning/artifacts/qa-finetuning-db63ab4.xml` → exit 0，539 passed，43.48s，无skip/xfail。
- 合计 **641 passed**；Ruff全范围通过。
- T12来源审计入口、字段专属支持证据、Decimal等价与raw局部字段评分均独立复测通过。CLI合成串联验证完整格式成功、缺记录/评测哈希变动失败；这是审计声明消费工具，不证明真人身份或实际来源支持率。
- T14主来源在真实模型消息与外层审计中一致，参考裁剪不丢来源；总prompt超预算拒绝，本地HTTP不继承环境代理、不跟随跳转，延迟/token聚合有回归。
- 真实Gold、外部审签、已审KB、100查询质量与模型配对均0/NOT_RUN；T15尚未集成，未运行模型/optimizer训练。用户既有修改保留。
