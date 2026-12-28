# T06 离线校准报告首验：`06d96d5`

- 固定 DEV `06d96d53fba59c3ef17ee02eaa49e544fdebfca1`；独立 QA cherry-pick `7390dd2`。QA 分支原缺主分支已提交的工作表导入器，先补入固定 `8ce33df`（QA cherry-pick `73a7a24`）；两次文档冲突均保留 QA 分支既有 T06 任务文档，未更改业务实现。
- **工具局部 PASS**：自编 100 对队列覆盖 0/99/100 决策，状态分别为 `INCOMPLETE_REVIEW`、`INCOMPLETE_REVIEW`、`REVIEW_REQUIRED`。即使 100/100，`calibration_signed_off=false`、`selected_threshold=null`；错误数按 T08 live 共用的 `exact or similarity >= threshold` 公式复算，恰好位于 `0.88` 的边界与 exact 覆盖均有效。错 source version、重复 pair、队列字节篡改拒绝。报告保留 manifest/queue/decision SHA 与已审/未审分母，不改原文件。
- CLI 对主工作区固定 `howtocook-351-v1` 的真实原队列做只读零决策检查：首跑 exit 0、100 队列/0 已审/`INCOMPLETE_REVIEW`/无签收；再次写同一输出 exit 2，不覆盖。队列 SHA 仍为 `e30a6d3c387d242331d2000cde627b5e729ef0b3f66da29ac2d4e31d2f3febf7`，manifest SHA 前后相同。此次输出与空决策文件仅在临时目录，自编 100 对不代表真人审阅。

验证命令：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t06_calibration_report.py finetuning/tests/test_calibration.py finetuning/tests/qa/test_t08_calibration.py finetuning/tests/qa/test_t06_pair_review_import_qa.py` → **28 passed**；锁定 Ruff 检校准模块、CLI 及相关测试 → **All checks passed**。初次因 QA 分支缺已有 `import_pair_reviews.py` 导致 DEV 自带 4 用例夹具初始化失败，补固定前置提交后 4 项全部通过；不是本次校准代码缺陷。

**整项仍 BLOCKED**：真实 100 对人审为 0，阈值 `0.88` 尚未人工校准，外部 reviewer 身份真实性无法由代码证明。报告只给离线统计，不能作为 T08 live 签收 proof、教师标签或训练资格；真实人工签收和后续教师试验均 **NOT_RUN**。
