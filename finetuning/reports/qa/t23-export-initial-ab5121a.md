# T23 0.8B 导出 preflight/merge 首验：`ab5121a`

- 固定 DEV SHA `ab5121a901d1f5e9a27d2ca53061d4a189916e8f`，QA cherry-pick `de2a86c`。唯一任务文档冲突保留 QA 分支已集成主线文本；三个业务/测试文件取固定提交。只验已提交的 preflight/merge；F16、量化及阶段质量回归代码尚未提交，**NOT_IMPLEMENTED / NOT_RUN**。
- 本轮自编夹具不是真人 Gold、真实训练或模型质量。未加载或训练目标模型。真实 Gold、两路 0.8B adapter 和人工导出选择仍为 0，正式导出 **BLOCKED**。

## T23-EXPORT-QA-001（P1，OPEN）：缺验证冻结与质量评估仍可进入合并

- 最小离线反例：提交 `stage=final`、`status=REVIEW_REQUIRED` 且 `blockers=[]` 的自编 T23 双模型矩阵，选择记录自报 `approved_for_export` 并绑定该矩阵及 0.8B direct pilot/adapter SHA。将 Gold、矩阵重算、模型 pin 与 pilot 结构用显式自编注入隔离后，**完全不提供 T16 validation freeze 或最终 assessment**，`t23_export.preflight()` 仍返回 `PREFLIGHT_ONLY_NO_EXPORT`；相同输入的模拟 `merge()` 可写 `MERGED_PENDING_PREPOST_QUALITY`。`preflight()` 的参数表没有这两份证据路径。反例测试为 **strict xfail**，不是验收通过。
- 预期：T23 最终候选只能由验证集冻结选择，最终 Gold 不能用于选择；所选 route/candidate 的质量门槛必须由实际逐行报告重算并有独立 assessment/签收。现有 T16 `assess_final()` 检 validation/final 隔离、冻结候选配置及各路质量门；T17 0.6B preflight 消费 final assessment、validation freeze、逐项 quality gates。0.8B 本入口只调用 T23 `compare_four_arm_matrices()`（比较状态为待审核），然后接受自报选择，未复用这些决策门。
- 影响：结构完整但不合格、或仅用最终 Gold 选出的 0.8B 候选可以合并并成为后续导出起点。人工选择字段的本地一致性并不能代替验证冻结或质量判据。该漏洞与真实人审身份认证无关；修复应在模型加载前重算/绑定评估，而非简单增加状态字符串。

## 已验证的固定范围

- 当前 preflight 重算 T23 四组对照，对同 Gold、模型/route pilot、adapter SHA、显式选择绑定、固定 0.8B 模型文件和 llama.cpp 版本做结构门。独立正常断言覆盖：自编完整格式的 direct 选择可达、交换 layered adapter 路径拒绝、已重写矩阵拒绝、选择绑定的 adapter SHA 不符拒绝；模拟 merge 仅在预检后执行、快照 selected adapter、标记待质量回归、版本不可覆盖。DEV 的缺 Gold/少于 300/缺四 pilot CLI 用例通过。
- 原严格 0.6B T17 `test_t17_export.py`、`test_t17_regression.py`、`test_t17_stage_run.py` 和独立 `qa/test_t17_export_evidence.py` 均通过；旧 T17 对 0.6B 的 pin 没有在本次提交中放宽。
- 命令：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t23_export_preflight.py finetuning/tests/test_t23_export.py finetuning/tests/test_t17_export.py finetuning/tests/test_t17_regression.py finetuning/tests/test_t17_stage_run.py finetuning/tests/qa/test_t17_export_evidence.py` → **28 passed、1 strict xfailed**。Ruff 检新增业务、脚本、DEV/QA 测试 → **All checks passed**；`git diff --check` 通过。

工具首版不能标完整通过：QA-001 OPEN，F16/量化/阶段质量回归尚未实现，真实候选输入仍缺。
