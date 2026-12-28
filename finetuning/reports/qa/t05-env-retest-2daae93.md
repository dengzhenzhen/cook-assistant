# T05 凭证来源独立复测：2daae93

- 日期：2026-11-18；DEV `b9c0c2c` 精确 cherry-pick 为 QA `2daae93`。基线：T05-QA-001/002 修复报告 `t05-retest-6d1dfd2.md`；本轮核查 MAIN 新发现的 T05-QA-003。
- 结论：**T05-QA-003 关闭；T05-QA-001/002 回归继续通过。采集工具和 IMPORT 局部通过，T05 全任务仍 BLOCKED**，没有 DeepSeek live 调用或每菜 2～3 个独立来源。

## T05-QA-003：CLI 凭证只从环境读取

- 修复版 `collect_sources.py` 删除 `--api-key-file`，只在正数调用/美元限额与 `--allow-paid` 通过后读取 `COOK_DEEPSEEK_API_KEY`。库的 `DeepSeekClient` 仍接受调用方传入内存密钥；本轮没有从 `.env`、配置文件或命令行取真实凭证。
- QA 独立以子进程测试三种无网络路径：设置测试用假值但使用默认零预算，CLI exit 2 并只报预算双门错误；给正数限额与 `--allow-paid` 但移除环境变量，exit 2 且仅报缺少 `COOK_DEEPSEEK_API_KEY`；传旧 `--api-key-file` 则被 argparse 拒绝为未知参数。三种情况均未创建 SQLite，输出不含测试用假密钥值。测试未发外部 HTTP。
- T05-QA-001/002 的 QA 测试继续通过：来源不足/空结果的 Search 缓存跨进程复用、已 Fetch 正文重跑不重复请求；live client 与模拟预算组合被拒，重试预算逐次受限。

## 验证

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t05_collection.py finetuning/tests/test_collection.py --tb=short
→ 28 passed in 6.79s。

PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests --tb=no
→ 259 passed in 11.85s。

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/src finetuning/scripts finetuning/tests
→ All checks passed!。
```

测试子进程的正数预算路径在密钥缺失处停止，没有进行真实认证请求；因此不能据此证明 live DeepSeek 行为、实际费用或真实跨运行缓存。固定 60 条仍只来自一个 GitHub 仓库/域名，不满足每菜 2～3 个独立来源，也未经过 T10 人工金标准审核。以上外部关卡维持 BLOCKED。
