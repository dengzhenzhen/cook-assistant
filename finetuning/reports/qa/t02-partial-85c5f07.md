# T02 部分交付独立 QA：85c5f07

- 日期：2026-11-18；被测 DEV commit：`85c5f07d74d2495c75f71e39248da7c92db22e58`，精确 cherry-pick 为 QA `090d740`。未检查 DEV 未提交的 T03 工作区。
- 结论：环境清单、锁文件、`smoke_model.py` 静态和 CLI 入口 **局部 PASS**；README 承诺的独立环境运行 `finetuning/tests` **FAIL**（T02-QA-001）；T02 整项 **BLOCKED / NOT RUN**，不能认定模型与 CPU 兼容性通过。
- 保留 T01 回归：本轮 T01 QA 与 DEV 测试均继续运行。

## 实际检查

| 检查 | 结果 | 命令或证据 |
| --- | --- | --- |
| 清单 JSON、脚本语法 | PASS | `/root/cook-assistant/.venv/bin/python -m json.tool finetuning/environment.json`、`-m py_compile finetuning/scripts/smoke_model.py`；均 exit 0。 |
| 锁文件离线一致性 | PASS | `UV_CACHE_DIR=/tmp/recipe-distillation-qa-uv-cache uv lock --project finetuning --python /root/cook-assistant/.venv/bin/python --check --offline` → `Resolved 88 packages`，exit 0。未安装依赖。 |
| 直接版本 pin 与锁版本 | PASS | 独立 QA 测试逐项比对 torch/transformers/TRL/PEFT/accelerate 与 dev 组的固定版本和 `uv.lock`。 |
| 模型与工具版本来源的本地一致性 | PASS | `environment.json` 的主模型、0.8B 对照、本地教师与 llama.cpp revision，主模型 config/tokenizer/template hash，API 模型名均出现在 `reports/t02.md`；只核对产物内部一致性，不以此替代远端来源独立核验。 |
| 0.6B/0.8B 配置区分 | PASS（配置结构） | 主学生与对照有不同 repo/revision；主学生含非思考模板开关；对照标明独立 T23 配置。没有实际加载两个模型。 |
| 冒烟脚本静态和异常 CLI 入口 | PASS | AST/编译通过；`--help` exit 0 且列出参数；无效参数 exit 2，导入训练依赖或下载前即退出。源码只选 `student` manifest 节点并将 repo/revision 交给 `snapshot_download`。 |
| README 所述独立环境可跑 `finetuning/tests` | FAIL | 独立环境锁无 `ortools`；从 `contract` 到 `cook_scheduler.engine` 的导入链需要它，见缺陷。 |
| 短 JSON、adapter、GGUF、CPU 推理 | NOT RUN | 未下载模型或安装训练栈；DEV 报告亦标未执行。 |

```text
工作目录：/tmp/recipe-distillation-qa
命令：PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa finetuning/tests/test_contract.py
结果：1 failed, 78 passed in 0.92s；exit 1
失败：finetuning/tests/qa/test_t02_environment.py::test_independent_lock_covers_documented_contract_test_runtime
```

测试使用已有根 `.venv` 的 Python/pytest/tomli；没有更改 DEV 独立环境，也没有安装大包、运行模型、调用付费 API。`smoke_model.py` 的 PEFT 部分是创建、保存、重新加载随机 LoRA adapter；没有训练步骤、损失掩码或质量验证，不能视为 T15 训练验收。

## 缺陷 T02-QA-001

- 任务 / commit：T02 / `85c5f07d74d2495c75f71e39248da7c92db22e58`。
- 严重程度：P2；状态：OPEN。
- 复现：查看 `finetuning/README.md` T02 部分的命令 `PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python -m pytest -q finetuning/tests`；对比 `finetuning/pyproject.toml` 与 `uv.lock` 无 `ortools`。运行独立 QA 断言 `PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t02_environment.py::test_independent_lock_covers_documented_contract_test_runtime` → exit 1。
- 预期：README 指示的独立环境测试命令所需运行依赖均在独立锁中；或者 README 明确用根项目环境运行这些集成测试。
- 实际：`recipe_distillation.contract → service.schemas → cook_scheduler.models` 的加载先执行 `cook_scheduler/__init__.py → engine.py → ortools.sat.python.cp_model`。`ortools` 未被独立锁包含，因此仅依据该锁安装的环境不能运行所承诺的测试命令。这是由静态导入链与锁内容确定的配置问题，本轮没有安装完整训练环境来重复运行该失败。
- 建议：把所需后端运行依赖纳入独立环境锁，或把 README 的测试命令改为现有根环境并清楚界定独立环境只用于模型冒烟；随后验证所记录的命令。

## 未完成验收

T02 的模型真实加载与短 JSON、adapter 保存/重载、GGUF 导出和 CPU 生成均 `NOT RUN`。模型与转换工具虽有版本或哈希，导出兼容性尚未证明，不能开始大规模训练。当前开发机 GPU 查询与根 `.venv` 缺训练栈的前置证据见 `t02-prerequisites.md`；目标生产 CPU 与性能预算仍未知。此次局部静态检查不改变这些阻塞状态。
