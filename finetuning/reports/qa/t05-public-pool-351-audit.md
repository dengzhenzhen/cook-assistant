# T05 扩充公开原文候选池独立只读审计

- 日期：2026-11-18；输入来自 root 工作树的 `finetuning/provenance/t05_howtocook_pool/manifest.json`、同目录 `LICENSE`，以及忽略的 `finetuning/data/public-pool/howtocook-58c1b9a-v1/sources.jsonl`。传输阶段回执为 `/tmp/recipe-distillation-public-pool-58c1b9a.stage.jsonl`。
- 结论：**351 条候选的来源字段、内容完整性和 T05 正文启发式预检通过**；这仅为同一 HowToCook 固定 commit 的未审核原文候选。真实 DeepSeek 调用、多域独立来源、真人质量审核、Gold/训练资格仍 **NOT_RUN / BLOCKED**。

## 核验结果

| 项目 | 结果 |
| --- | --- |
| 数据集和许可哈希 | `sources.jsonl` SHA-256 为 `f81bc9f1f780532ba1d6852ee07800f57e8d90aa682d7fccc2aeea2e02ab7039`，匹配 manifest；LICENSE 哈希也匹配。固定上游 commit `58c1b9af7900a9489c340bca39ef94a9a62314b1`。 |
| 父 60 条 | 父文件 SHA-256 与 `parent_dataset_sha256=3eb2f3ac326a6501bd8adc173bb26277f446a466432e2038f24d5356041f2e34` 一致；新池内同 source_id 的 60 行与父文件整行完全相同。池内真正新增 **291 条**，不是 351+60。 |
| 逐条字段和正文 | 351/351 source ID、URL、正文 SHA-256、Git blob SHA-1、UTC 抓取时间、许可依据与 manifest 一致。351/351 URL 通过 `safe_source_url`，正文通过 `full_recipe_text`，并与阶段回执的正文、URL、时间和路径一致。回执 `git_blob_sha==expected_blob_sha` 且按本地 UTF-8 原文重算 Git blob SHA-1 相同。 |
| 唯一性与范围 | 351 个 source ID、URL、内容哈希及阶段回执 URL 均唯一；family ID 与 source ID 一致。路径只在 `dishes/` 下，覆盖 9 个目录，无 `template`/`drink`。来源域名只有 `github.com` 一个。 |
| 资格和费用声明 | manifest 的 `human_reviewed=false`、`training_eligible=false`、`gold=false`、`deepseek_calls=0` 与审计定位一致。 |

9 目录数量：aquatic 28、breakfast 25、condiment 10、dessert 19、meat_dish 111、semi-finished 10、soup 24、staple 59、vegetable_dish 65；合计 351，与 manifest 一致。

## 实际命令和边界

```text
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_public_candidates.py /root/cook-assistant/finetuning/provenance/t05_howtocook_pool/manifest.json /root/cook-assistant/finetuning/data/public-pool/howtocook-58c1b9a-v1/sources.jsonl
→ verified 351 public candidate originals; training_eligible=false

独立 Python 逐行断言（读取上述三个文件、父60文件和阶段回执；调用 collection.full_recipe_text/safe_source_url；重算 SHA-256 与 Git blob SHA-1）
→ pool=351 parent_exact=60 new=291 stage_receipts=351 body_preflight=351 utc=351 unique_ids_urls_hashes=351
→ 9 categories agree; single_domain=github.com; no_template_or_drink=true; training_eligible=false
```

本轮没有重复联网抓取，也未把正文加入 Git。阶段回执与本地哈希可证明记录相互一致，不能单凭这些文件独立证明远端仓库对每条内容的当前状态或两次传输重试过程；上游 commit 固定及回执的远端核验由采集阶段执行。T05 正文启发式通过不等于人工确认食材、步骤、许可适用范围或训练质量。单域来源不满足每菜 2～3 个独立来源的外部验收。
