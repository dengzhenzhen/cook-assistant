# 数据工具组件集成验证

- 被测主分支：0ef484a；T05仅工具/IMPORT局部通过、T06仅离线工具局部通过，整任务未验收。
- 全回归：`PYTHONPATH=backend:finetuning/src timeout 240 .venv/bin/python -m pytest -q backend/tests finetuning/tests` → exit0，361 passed，1条既有Starlette/httpx警告，36.81s。
- Ruff：`ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。
- `verify_public_candidates.py`核60条固定原文；root新SQLite导入60、重复导入0，DeepSeek调用0。
- `clean_sources.py`独立重建60 clean、60簇、0隔离、100待审核对；四个数据文件hash与DEV/QA已记录manifest一致。
- Root原文/数据库/派生产物均在忽略的finetuning/data目录，完整路径见.agent-state/progress.md。`verify_snapshot.py finetuning/data/main-snapshots/howtocook-0ef484a-v1` → verified 120 layer records。
- 真人复核0对，阈值0.88未校准、training_eligible:false；未运行真实DeepSeek、教师100配对、SFT或发布压测。用户已有未提交改动保持原样。
