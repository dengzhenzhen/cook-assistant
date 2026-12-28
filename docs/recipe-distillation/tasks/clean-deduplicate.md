# T06：正文清洗与近重复聚类

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：离线工具局部QA通过；100对真人审核0、阈值未校准，整项BLOCKED。
- 范围：首版。
- 前置任务：[T05](./search-fetch.md)。
- 负责人：DEV；开始日期：2026-11-18；清洗规则版本：`t06-1.0`。

## 任务描述

去除广告导航和转载重复，保留完整烹饪语义，为防泄漏切分建立 family_id。

## 实现方案细节

1. 保留食材、用量、步骤、火候与时间；清除导航、评论和无关推荐，保留 raw→clean 对照。
2. 先按规范化内容哈希精确去重，再用字符 n-gram/MinHash 等近重复方法聚类，阈值用人工样本校准。
3. 转载、改写和未来增强样本共享 family_id；低质量和混合多菜谱记录进入隔离区。

## 交付物

- 清洗规则与去重配置。
- 去重簇、隔离清单和抽查报告。

## 验收准则

- [ ] 已建立 100 对真实原文候选的人工复核队列；人工审核 0 对，误合并、漏合并与 0.88 阈值校准 **NOT_RUN / BLOCKED**。
- [x] DEV 对固定 60 篇逐条核对：仅清除固定页脚与独立图片链接；非图片正文的用量词、编号步骤顺序及 raw→clean 对照 60/60 保留。仍待独立人工抽查。
- [x] 60 条可用正文都有确定性 T06 `family_id`；混排/低质量规则会在 T03 clean 阶段标失败并写隔离清单，不进入后续 labeled 队列。此批实际隔离 0，规则边界由自编测试验证。
- [x] 实际验证、产物与未通过项如下。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；独立 QA 待验收。
- 配置及数据版本：T05 HowToCook 60 篇固定 commit `58c1b9af7900a9489c340bca39ef94a9a62314b1`、输入 JSONL SHA-256 `3eb2f3ac326a6501bd8adc173bb26277f446a466432e2038f24d5356041f2e34`；T06 规则 `t06-1.0`、字符 3-gram Jaccard 暂定阈值 `0.88`，未校准。T03 source/raw 不改写；clean 阶段和独立簇映射按任务与版本记录。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/clean_sources.py --database finetuning/data/t05-public-candidates-final.sqlite --output-root finetuning/data/t06 --version howtocook-58c1b9a-t06v7 --snapshot-root finetuning/data/t06-snapshots --parent-version howtocook-58c1b9a-t06v6` → 60 raw、60 clean、60 簇、0 隔离、100 对复核候选，`human_reviewed_pairs: 0`、`training_eligible: false`。`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_snapshot.py finetuning/data/t06-snapshots/howtocook-58c1b9a-t06v7` → 120 layer records（60 raw + 60 clean）。全量 `finetuning/tests` → 96 passed；Ruff 针对新增模块、脚本和测试 → All checks passed。逐条 raw→clean 审计 60/60 非图片正文用量与编号步骤保留。重跑同版本由不可覆盖检查拒绝；相同输入导出 clean/cluster 文件哈希稳定。
- 产物链接：[清洗与聚类实现](../../../finetuning/src/recipe_distillation/cleaning.py)、[运行脚本](../../../finetuning/scripts/clean_sources.py)、[测试](../../../finetuning/tests/test_cleaning.py)、[不含正文的运行 manifest](../../../finetuning/provenance/t06_howtocook/manifest.json)。本地忽略产物：`finetuning/data/t06/howtocook-58c1b9a-t06v7/{clean,clusters,quarantine,review_pairs}.jsonl` 与 `finetuning/data/t06-snapshots/howtocook-58c1b9a-t06v7/`。
- 已知限制与后续动作：100 对候选尚未有真人判断，不能把队列数量当已审数量；阈值 `0.88` 只是起点，本批 60 个单篇簇不证明误合并/漏合并率。清洗只识别保守 Markdown 模式，未知网页结构可能过度隔离；混排、多做法须人工确认。跨链近重复簇有 `cross_chain_review_needed`，未人工确认的簇不能作为无泄漏切分的最终依据。T05 真实 DeepSeek 搜索及每菜 2～3 来源仍未通过外部验收；这些 clean 记录不是教师标签、金标准或可训练样本。

## MAIN组件集成记录

- T06开发2e3f723，QA af63321，集成0ef484a；60 clean/60簇/0隔离/100未审核对，快照120层记录。
- 主工作区集成回归361 passed、Ruff通过。仅组件通过，不标记全任务已验收；实际未完成项保留原门槛。

### 审核工作表回收

第一批 100 对本地工作表位于 `finetuning/data/reviews/t06-howtocook-0ef484a-review-worksheet.csv`。审核者填写 `human_label`、`reviewer_id` 和 ISO 8601 格式的带时区时间。回收时使用 `python3 finetuning/scripts/import_pair_reviews.py --queue ORIGINAL_QUEUE.jsonl --worksheet COMPLETED.csv --output DECISIONS.jsonl`，导入器校验配对和来源版本并跳过空行。决策文件仍需按 T08 说明附上去重阈值校准及人工签收。

校准分析可运行 `PYTHONPATH=backend:finetuning/src python finetuning/scripts/report_pair_calibration.py --queue ORIGINAL_QUEUE.jsonl --decisions DECISIONS.jsonl --manifest T06_MANIFEST.json --output CALIBRATION_REPORT.json`。入口要求原队列字节与 T06 manifest 的 SHA 和行数一致，逐条核导入的人审决定与左右任务、来源版本、审核者及带时区时间；按 T08 教师门的 `similarity >= threshold or exact` 规则计算原阈值误合并/漏合并，以及候选阈值对已审核样本的取舍。分母分别为人工标 `different`/`same` 的已审核对，分母为零时率为 `null`。报告只用于人工选阈值和复核，`selected_threshold:null`、`calibration_signed_off:false`；即使达到 100 对，也不会自动生成 T08 所需的来源/clean/DB 校验及真人签收证明。当前仍是 100 对待审、0 对已审，实际校准和阈值决定 `NOT_RUN / BLOCKED`。

- 2026-12-02 离线校准报告工具经独立 QA `0e1ce13` 验证，28 项定向通过，MAIN 合入前复跑新增 8 项通过。实际队列零审核生成 `INCOMPLETE_REVIEW`，不选阈值、不签收；禁止覆盖已有报告。真人审核仍 0/100，完整校准及 T08 真实标注继续 BLOCKED。[独立报告](../../../finetuning/reports/qa/t06-calibration-report-06d96d5.md)

本地审核辅助表 `finetuning/data/reviews/t06-howtocook-0ef484a-difference-guide.csv` 对照 100 对原文的差异行，并按相似度距 0.88 的距离排序。按「审核表行号」关联原工作表，最终判断填入原工作表。辅助表为本地生成产物。

可直接在浏览器打开 [T06 菜谱对照网页](../../../finetuning/t06-review.html)，从 `finetuning/data/reviews/` 选择审核表 CSV 查看完整原文，或选择差异表 CSV 查看差异行。按配对编号跳转或逐对浏览，判断结果填回原审核表。网页在本地读取文件。
