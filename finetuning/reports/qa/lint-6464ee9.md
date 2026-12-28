# 独立 Ruff 阶段检查：6464ee9 基线

- 日期：2026-11-18；固定 DEV 功能基线：`6464ee9`（QA cherry-pick `9c96540`）；前置 QA T03 验收 `71692fa`。未读取 DEV 未提交的 T07 工作区。
- 结论：**全范围 lint FAILED**，剩余 3 项在 DEV 文件；QA 自有测试 lint **PASSED**。T01/T02/T03 功能回归仍 **136 passed**，未改变其先前验收结论。
- Ruff 版本：`0.14.5`，遵循 `finetuning/pyproject.toml` 的 `[tool.ruff]` 配置；只下载 Ruff（13.2 MiB），独立缓存与工具目录位于 `/tmp`，未安装训练依赖或模型。

## 命令、结果与环境

```text
首次默认沙箱：uvx 使用默认工具目录 /root/.local/share/uv/tools，因只读文件系统退出 2。
改用 UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache 与 UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools：默认沙箱 PyPI DNS 查询失败，退出 2。
受审升级，限制单次下载/执行 120 秒：
UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools timeout 120s uvx --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests
实际 17.3 秒；下载并仅安装 Ruff 0.14.5；初次发现 5 项，exit 1。

仅 QA 文件修复：uvx --offline --from ruff==0.14.5 ruff check --fix finetuning/tests/qa/test_t01_contract.py finetuning/tests/qa/test_t02_environment.py
结果：2 fixed, 0 remaining；只移除两个 QA 文件导入块后的多余空行。

复查全范围：uvx --offline --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests
结果：3 errors；exit 1。
复查 QA 目录：uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa
结果：All checks passed!；exit 0。
功能回归：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa finetuning/tests/test_contract.py finetuning/tests/test_data_store.py
结果：136 passed in 5.29s；exit 0。
```

## 缺陷 QA-LINT-001

- 关联任务 / commit：T01 的 `contract.py` 与 `test_contract.py`，T03 的 `test_data_store.py`；固定功能基线 `6464ee9`，QA 工作树含先前 T01/T03 指定提交。严重程度：P3；状态：OPEN。
- 复现：在仓库根按上方全范围 `ruff check` 命令执行，无需模型或付费 API。
- 预期：按已配置的 Ruff 规则，`finetuning/src`、`scripts`、`tests` 全范围 exit 0。
- 实际：`finetuning/src/recipe_distillation/contract.py:3` `I001`、`finetuning/tests/test_contract.py:1` `I001`（导入块格式）；`finetuning/tests/test_data_store.py:2` `F401`（未使用的 `pathlib.Path`）；exit 1。QA 自有测试中的两项 `I001` 已单独修复，不计入当前剩余错误。
- 建议：DEV 只修这三个文件的导入格式/未使用导入，再在同版 Ruff 下运行全范围命令；QA 按 MAIN 指定的新提交复测。没有对 DEV 文件自动格式化或修改业务代码。

Ruff 结果是代码风格/静态导入检查，不表示训练、模型兼容性或真实数据审核已完成。T02 的模型/adapter/GGUF CPU 项仍为 `NOT RUN`。
