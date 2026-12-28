# T11 来源及排除修复独立复测：DEV 82b793f

- 日期：2026-11-19；固定 DEV `82b793f`，QA cherry-pick `6134e11`。自编输入和本地真实 Qwen3-0.6B tokenizer；没有真人 Gold/校准、训练或联网。
- 结论：T11-QA-001～005 **CLOSED**，新增 T11-QA-006/P2 **OPEN**；T11 工具局部仍 **FAIL**，整项 **BLOCKED**。

## 已修复分支的独立证据

- QA-003：仅替换外部真人审核、T06 校准和 2,000 条计数前置，用**实际 `pack()`** 将一条自编 `retrieve_by_name/source_not_found` 非成功样本串联到落盘。真实 `_gold_snapshot()` 读取 300 条自编格式 Gold/exclusion，真实固定 tokenizer 计 token；产出 train、RAG 排除文件与 manifest。文件 SHA、review hash、prompt/schema hash 与 manifest 一致；相同输入在第二新目录得到逐文件同字节，重用同版本拒绝覆盖；Gold request 冲突在新目标目录创建前阻断。该测试显式绕过真人/数量门槛，输出中的 `training_eligible:true` **不代表真实数据有资格**。
- QA-004：目录已知 `番茄炒蛋/西红柿炒鸡蛋` 对 source-free Gold 和跨 train/test 均被拒；同名但不同来源、不同完整做法的 source-backed 样本不被别名规则一律排除。
- QA-005：300 条 source-backed Gold/exclusion 的正确来源字段和 SHA 可读；只把首条 exclusion family 改错且同步计算文件/manifest 哈希，仍被 `provenance mismatch` 拒绝。
- QA-001 的 1,999 原始 + 1 条实质不同增强计数、尾换行去重和冲突标签拒绝，QA-002 的 direct/layered Schema payload 与提示哈希仍通过。

## 新问题：T11-QA-006 / P2

T10 `audit()` 对 source-backed Gold 使用 `(source_id,source_version)` 判重；同一 `retrieve_by_name("番茄炒蛋")` 可以绑定两个**不同真实完整来源/做法**，两个来源各有独立 Gold 记录。T11 82 版 `_gold_snapshot()` 改按 request hash 全局判重。最小格式反例：300 条自编 Gold，首两条相同菜名/请求哈希但来源 ID、family、raw hash 不同；每条 exclusion 与自身 source 字段完全吻合，文件和 manifest 哈希也吻合。实际 loader 抛 `T10 gold/exclusion provenance mismatch`。预期遵守 T10 已冻结身份约定，仍拒绝 source-free 同请求重复；若要收紧 Gold 身份需先在 T10/T12 明确版本和请求 ID 语义。QA 严格 xfail。

```text
PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t11_pack.py finetuning/tests/test_split_pack.py --tb=short
→ 28 passed, 1 xfailed in 7.79s（唯一 xfail 为 QA-006）
```

真实 2,000 条训练集、真实 Gold 排除、未见来源挑战、类别比例、完整长度分布和 RAG 消费者排除均 **NOT_RUN**。自编串联仅证明工具路径。
