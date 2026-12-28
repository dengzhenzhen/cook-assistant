# T06 扩充 351 原文池只读产物审计

- 日期：2026-11-19；依据 MAIN 固定元数据 `fb5b449` 的 `finetuning/provenance/t06_howtocook_pool/`，读取 root ignored `data/public-pool-clean/howtocook-351-v1/` 与 `data/public-pool-snapshots/howtocook-351-v1/`。未重新抓取来源或运行清洗。
- 结论：**清洗/聚类/快照产物内部完整性通过**；T06 真人相似度校准仍 **BLOCKED**。这不是 T10 真人审核或 Gold。

| 核验 | 独立结果 |
| --- | --- |
| 跟踪元数据 | tracked `manifest.json` 与 ignored 运行 manifest 字节一致；tracked `snapshot-manifest.json` 与 ignored 快照 manifest 字节一致。四份 JSONL 的逐文件 SHA-256 和行数均与跟踪 manifest 相同。 |
| 351 正文链 | clean 351/351 的 source ID/version、原文 SHA-256 和 URL 对应上游 351 候选池；每条 clean_text 的 SHA-256 与 clean_hash 一致。 |
| 簇与隔离 | 351 clean、351 cluster，每簇单篇，`cross_chain_review_needed=0`；quarantine 0。单篇簇不能证明跨站转载或近重复召回率。 |
| 复核队列 | 100 对 review_pairs 全部 `human_reviewed=false`、`human_label=null`。manifest 的 `human_reviewed_pairs=0`、`threshold_human_calibrated=false`、暂定阈值 `0.88`、`training_eligible=false` 均保留。 |
| 快照 | 固定版 `verify_snapshot.py` 验证 **702 layer records**：351 raw + 351 clean；labeled/reviewed/splits 文件为空。 |

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_snapshot.py /root/cook-assistant/finetuning/data/public-pool-snapshots/howtocook-351-v1
→ verified howtocook-351-v1: 702 layer records

独立本地 Python 逐行哈希、数量、source/raw/clean/URL/version 和 cluster 成员断言
→ clean_to_source_351=pass; clean_sha_351=pass; clusters=351 singleton=351;
   review_pairs=100 pending; human_reviewed=0
```

原始 60 条的既有 T06 队列未在本轮重跑或改写。T06 校准须真人判断至少 100 对并核算误合并、漏合并和阈值；当前队列仅是待审核对象。351 条仍为单一来源域的未审核候选，不作为真实教师质量、训练或 Gold 通过证据。
