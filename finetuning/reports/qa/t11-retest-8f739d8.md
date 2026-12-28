# T11 独立复测：DEV 8f739d8

- 日期：2026-11-19；DEV `8f739d8`，QA cherry-pick `1824a65`。仅自编 fixture、真实本地固定 tokenizer；无真人审核、真实 Gold、模型推理或联网。
- 结论：QA-001 **CLOSED**；QA-002、QA-003、QA-004 **OPEN**，工具局部 **FAIL**；T11 整项 **BLOCKED**。

## 已关闭 QA-001

固定实现对 train 的规范化正文去重后计数，1,999 原始加 1 条有实质不同输入的增强，共 2,000 个不同有效格式样本，在符合类别比例与非空 validation/test/challenge 条件下通过；原始与增强数分别为 1,999/1。只添尾换行的重复正文不增计，归一化相同而答案冲突则拒绝。测试专门隔离计数逻辑，**不证明**这些自编正文真的完成人审或 T07/T09 校验。

## 新问题

| ID / 严重性 | 最小复现、预期与实际 |
| --- | --- |
| T11-QA-003 / P1 | 在实际 `pack()` 路径用一条合法形状的 `retrieve_by_name/source_not_found` 非成功训练记录；只替换外部真人审核、T06 校准和 2,000 数门槛，其余 Gold 文件哈希、真实 tokenizer、构造、泄漏检查与写盘保持原实现。`build_examples()` 生成的 item 没有 `request`，`_leakage_checks()` 遇 `source_text=None` 读取 `item["request"]`，抛 `KeyError: 'request'`，打包无法成功。预期来源缺失菜名负例可打包并受 Gold 排除保护。QA 严格 xfail。 |
| T11-QA-004 / P1 | 固定目录别名 `番茄炒蛋` / `西红柿炒鸡蛋` 在 `alias_map()` 中同根，但规范化 hash 不同、三元组 Jaccard=0。Gold source-free `番茄炒蛋` 只有 request hash、无 source/family；train 菜名用别名 `西红柿炒鸡蛋` 时 `_leakage_checks()` 未拒绝。train/test 两侧互换别名也未拒绝，虽然挑战集的显式 unseen_name 会另用别名表。预期 Gold 等价请求及跨集合别名不得泄漏；两条严格 xfail。 |
| T11-QA-005 / P1 | `_gold_snapshot()` 校验 Gold 与 exclusion 文件 SHA、数量，却只按 `request_sha256` 对齐。用 300 条自编 Gold 构造自洽 manifest/hash，仅将首条 exclusion `family_id` 改成错误值，快照仍通过；后续阻断集将采用错误 family。预期 source ID/version、raw/clean hash、family 与 Gold 行逐字段一致，避免看似完整的排除文件遗漏 Gold 来源。严格 xfail；不推定真实 T10 冻结文件已受篡改。 |

QA-002 的 direct/layered 提示缺 T07 字段契约仍 OPEN（见初验报告）。QA-003 的合成串联目前在泄漏阶段中断，尚未观察到此路径的 manifest 实际写盘/重复版本保护；不能把 helper 通过写成端到端通过。Gold/exclusion 的独立 helper 排除、真实 tokenizer 非思考 token 数、真实 T07 完整答案过长分流均有局部通过。训练审核 JSONL 在 audit 后以其 hash 再读一次，输入未变会继续；本轮没有并发修改测试，不声称冻结竞态验收。

```text
PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t11_pack.py finetuning/tests/test_split_pack.py --tb=short
→ 15 passed, 6 xfailed in 5.55s（QA-002 2、QA-003 1、QA-004 2、QA-005 1）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t11_pack.py finetuning/src/recipe_distillation/split_pack.py finetuning/src/recipe_distillation/training_protocol.py finetuning/tests/test_split_pack.py
→ All checks passed!
```

真实 2,000 条训练集、类别比例、跨来源未见挑战、Gold/RAG 排除及相同输入重包仍 **NOT_RUN**。模拟的 Gold manifest 与审核记录不具真人资格；T06 人审校准 0、T10 真人 Gold 0。
