# T05 古籍候选隔离导入复测

被测固定版本为 `0bb68b4`，包括开发提交 `93f048f` 和修复 `8d8c1be`。QA 使用独立 Git 快照，未读取 DEV 未提交文件。

使用本地保留的 MediaWiki 修订 1740819 回执和粉蒸肉原文。重新计算整章 SHA-1，与上游回执一致。待导入片段在该章唯一出现。独立试跑验证首导 1 条、重跑 0 条。SQLite 保存精确原文、SHA-256、固定修订与章节定位、许可依据和专用候选任务。首导与重跑账本绑定原清单的 SHA-256，两次均为 0 个 API 请求。未向远端重新请求文档，未调用付费接口。常规导入与模拟 Search/Fetch 保持原正文门槛，T06 清洗不会消费该候选任务。

| 缺陷 | 独立复测证据 | 状态 |
| --- | --- | --- |
| T05-PROSE-QA-001 | 注入来源和任务之间的异常后重开原库重试。另由子进程执行 `os._exit(17)` 模拟同一位置的突然退出，确认来源、任务、阶段与回执均没有残留，随后原清单重跑成功。 | 通过 |
| T05-PROSE-QA-002 | 同一空库的古籍与常规导入使用独立连接交错执行，只有一种任务类型落库。另在 Collector 初始化后由古籍导入先提交，随后 Collector 在发出模拟请求前拒绝使用该库。 | 通过 |
| T05-PROSE-QA-003 | 在已提交的运行中阶段上，分别在外层事务内调用完成或失败接口并再写版本，故意回滚后精确复核阶段恢复至原状态及原重试计数，第二个来源版本未保留。 | 通过 |

## 回归命令

在对应 Git archive 快照根目录运行。独立脚本、固定原文和 JUnit XML 保存在本机临时目录。

```bash
qa_dir=/tmp/t05-prose-qa-mrPo72
PYTHONPATH="$PWD/backend:$PWD/finetuning/src" /root/cook-assistant/.venv/bin/python \
  -m pytest -q --junitxml "$qa_dir/final-0bb68b4.xml" \
  "$qa_dir/test_prose_final_independent.py" \
  finetuning/tests/test_collection.py finetuning/tests/test_data_store.py \
  finetuning/tests/qa/test_t05_collection.py finetuning/tests/qa/test_t05_budget_boundaries.py \
  finetuning/tests/qa/test_t05_structured_ingredients.py finetuning/tests/qa/test_t06_cleaning.py
```

独立复测合计 152 项通过，退出 0。
本次验收范围为隔离候选导入及邻近回归。T05 全量多来源验收、T06 古籍清洗和正式训练未在此次复测执行。
