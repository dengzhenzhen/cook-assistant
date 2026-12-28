# T05 结构化配料栏独立复测：`29b928c`

固定 DEV `29b928c`，独立 QA cherry-pick `239e633`。T05-STRUCT-QA-001 与 QA-002 的 strict xfail 均撤为正常断言；占位配料栏、目录文字和连续 wiki 导航列表现在拒绝。旧材料栏、结构化真实操作及编号步骤正例仍通过。

本地固定啤酒鸭修订 78930 原文为 1303 UTF-8 字节；SHA-1 `5e391de8d61d813d86664f4e48a7f8da17879406` 与候选收据一致，`full_recipe_text` 接受。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_collection.py finetuning/tests/qa/test_t05_structured_ingredients.py` → **41 passed**；锁定 Ruff 检业务及相关测试 → **All checks passed**。两项 QA 缺陷在工具边界 **CLOSED**。未调用付费 API；T05 真实 DeepSeek 与全量多来源验收仍 **NOT_RUN / BLOCKED**。
