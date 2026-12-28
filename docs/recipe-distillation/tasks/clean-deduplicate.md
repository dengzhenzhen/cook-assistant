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

- [ ] 已建立 100 对真实原文候选的人工复核队列；已回收 100 对，均为不同菜谱；本批误合并为 0，漏合并率缺分母，0.88 阈值校准待补充审核和签收。
- [x] DEV 对固定 60 篇逐条核对：仅清除固定页脚与独立图片链接；非图片正文的用量词、编号步骤顺序及 raw→clean 对照 60/60 保留。仍待独立人工抽查。
- [x] 60 条可用正文都有确定性 T06 `family_id`；混排/低质量规则会在 T03 clean 阶段标失败并写隔离清单，不进入后续 labeled 队列。此批实际隔离 0，规则边界由自编测试验证。
- [x] 实际验证、产物与未通过项如下。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；独立 QA 待验收。
- 配置及数据版本：T05 HowToCook 60 篇固定 commit `58c1b9af7900a9489c340bca39ef94a9a62314b1`、输入 JSONL SHA-256 `3eb2f3ac326a6501bd8adc173bb26277f446a466432e2038f24d5356041f2e34`；T06 规则 `t06-1.0`、字符 3-gram Jaccard 暂定阈值 `0.88`，未校准。T03 source/raw 不改写；clean 阶段和独立簇映射按任务与版本记录。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/clean_sources.py --database finetuning/data/t05-public-candidates-final.sqlite --output-root finetuning/data/t06 --version howtocook-58c1b9a-t06v7 --snapshot-root finetuning/data/t06-snapshots --parent-version howtocook-58c1b9a-t06v6` → 60 raw、60 clean、60 簇、0 隔离、100 对复核候选，`human_reviewed_pairs: 0`、`training_eligible: false`。`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_snapshot.py finetuning/data/t06-snapshots/howtocook-58c1b9a-t06v7` → 120 layer records（60 raw + 60 clean）。全量 `finetuning/tests` → 96 passed；Ruff 针对新增模块、脚本和测试 → All checks passed。逐条 raw→clean 审计 60/60 非图片正文用量与编号步骤保留。重跑同版本由不可覆盖检查拒绝；相同输入导出 clean/cluster 文件哈希稳定。
- 产物链接：[清洗与聚类实现](../../../finetuning/src/recipe_distillation/cleaning.py)、[运行脚本](../../../finetuning/scripts/clean_sources.py)、[测试](../../../finetuning/tests/test_cleaning.py)、[不含正文的运行 manifest](../../../finetuning/provenance/t06_howtocook/manifest.json)。本地忽略产物：`finetuning/data/t06/howtocook-58c1b9a-t06v7/{clean,clusters,quarantine,review_pairs}.jsonl` 与 `finetuning/data/t06-snapshots/howtocook-58c1b9a-t06v7/`。
- 已知限制与后续动作：初版运行时尚未收到真人判断；阈值 `0.88` 只是起点，本批 60 个单篇簇不证明误合并/漏合并率。清洗只识别保守 Markdown 模式，未知网页结构可能过度隔离；混排、多做法须人工确认。跨链近重复簇有 `cross_chain_review_needed`，未人工确认的簇不能作为无泄漏切分的最终依据。T05 真实 DeepSeek 搜索及每菜 2～3 来源仍未通过外部验收；这些 clean 记录不是教师标签、金标准或可训练样本。

## MAIN组件集成记录

- T06开发2e3f723，QA af63321，集成0ef484a；60 clean/60簇/0隔离/100未审核对，快照120层记录。
- 主工作区集成回归361 passed、Ruff通过。仅组件通过，不标记全任务已验收；实际未完成项保留原门槛。

### 审核工作表回收

第一批 100 对本地工作表位于 `finetuning/data/reviews/t06-howtocook-0ef484a-review-worksheet.csv`。审核者填写 `human_label`、`reviewer_id` 和 ISO 8601 格式的带时区时间。回收时使用 `python3 finetuning/scripts/import_pair_reviews.py --queue ORIGINAL_QUEUE.jsonl --worksheet COMPLETED.csv --output DECISIONS.jsonl`，导入器校验配对和来源版本并跳过空行。决策文件仍需按 T08 说明附上去重阈值校准及人工签收。

校准分析可运行 `PYTHONPATH=backend:finetuning/src python finetuning/scripts/report_pair_calibration.py --queue ORIGINAL_QUEUE.jsonl --decisions DECISIONS.jsonl --manifest T06_MANIFEST.json --output CALIBRATION_REPORT.json`。入口要求原队列字节与 T06 manifest 的 SHA 和行数一致，逐条核导入的人审决定与左右任务、来源版本、审核者及带时区时间；按 T08 教师门的 `similarity >= threshold or exact` 规则计算原阈值误合并/漏合并，以及候选阈值对已审核样本的取舍。分母分别为人工标 `different`/`same` 的已审核对，分母为零时率为 `null`。报告只用于人工选阈值和复核，`selected_threshold:null`、`calibration_signed_off:false`；即使达到 100 对，也不会自动生成 T08 所需的来源/clean/DB 校验及真人签收证明。当前回收结果见下方「真人判定回收与补充审核」。

- 2026-12-02 离线校准报告工具经独立 QA `0e1ce13` 验证，28 项定向通过，MAIN 合入前复跑新增 8 项通过。实际队列零审核生成 `INCOMPLETE_REVIEW`，不选阈值、不签收；禁止覆盖已有报告。该次验证的真人审核为 0/100。[独立报告](../../../finetuning/reports/qa/t06-calibration-report-06d96d5.md)

本地审核辅助表 `finetuning/data/reviews/t06-howtocook-0ef484a-difference-guide.csv` 对照 100 对原文的差异行，并按相似度距 0.88 的距离排序。按「审核表行号」关联原工作表，最终判断填入原工作表。辅助表为本地生成产物。

可直接在浏览器打开 [T06 菜谱对照网页](../../../finetuning/t06-review.html)，从 `finetuning/data/reviews/` 选择审核表 CSV 查看完整原文，或选择差异表 CSV 查看差异行。按配对编号跳转或逐对浏览，判断结果填回原审核表。网页在本地读取文件。

## Wikibooks 输入兼容性复现

基于 T05 固定来源索引 `b27f012`，复制合并库到本地隔离目录 `finetuning/data/wikibooks-clean/`，用 `clean_sources.py --database <隔离库> --output-root <隔离目录> --version t06-wikibooks-b27f012` 执行。12 条全部隔离，其中 9 条为 `missing_ingredients`，3 条为 `multiple_recipe_titles`，可用正文 0 条。当前清洗器按 Markdown 识别材料标题和步骤，MediaWiki 标题与井号列表不符合该结构。多标题类仍需逐条区分语法误判与真正多做法，例如豆浆原文包含两种做法。

隔离目录中的清单和逐条原因可供复现。后续实现需保留原始正文和哈希，对固定 Wikibooks 来源单独识别结构，保留多做法保护与现有 HowToCook 回归。此运行未生成可供训练的记录，未更新 100 对人工校准队列。

独立 QA 对照 12 条原文，确认 3 条多标题记录对应麻婆豆腐、鱼香肉丝、蛋炒饭。其井号步骤是 MediaWiki 有序列表，三页各只有一道菜。豆浆确有白豆浆与黑豆浆两套材料和做法。独立开发树已开始实现格式识别；复测需逐条核对正文与哈希、原 Markdown 路径和多做法隔离。单菜页面仍需满足完整步骤等原质量门槛。

独立 QA 在 `f5eed81` 重放 12 条，10 条可清洗，豆浆和皮蛋豆腐分别因多配方与单步骤隔离。10 条原文和清洗哈希逐条核对一致。另用原 60 条与 351 条 HowToCook 输入重跑，清洗、聚类、隔离和候选配对文件的哈希与原记录一致。新发现材料行仅含未展开模板、分类链接或「无」时仍可能误收，登记为 `T06-WIKI-QA-001`。本版尚未集成，DEV 修复中。

## 真人判定回收与补充审核

原队列 100 对真人判定已导入本地 `finetuning/data/reviews/t06-howtocook-0ef484a-decisions.jsonl`，全部为 `different`。审核人取本地 Git 用户名，时间以提交表填写前的文件修改时间作为批次时间。最高相似度 0.347368，0.88 下本批没有误合并。校准报告为 `REVIEW_REQUIRED`，未选择阈值，未签收。原队列和冻结产物保留。

用 HowToCook 固定版本及每个路径最近六次变动的真实 Git 正文生成补充表 `finetuning/data/reviews/t06-howtocook-history-worksheet.csv`，固定右侧正文与本地采集原文一致。同路径历史候选过滤精确重复和不合格正文，从 299 个有合格变动的路径各取最接近 0.88 的一对，再取最接近阈值的 24 对，分数范围 0.863309–0.893617，其中 7 对达到 0.88。配对 JSONL 保留左右 commit、原文哈希与来源 URL，待人工填写。该批用于检验文本相似度，同路径历史版本通常共享来源谱系，不能代表跨发布者近重复分布，也不直接替代原队列签收。

## Wikibooks 清洗修复集成

修复 `e35e8eb` 经独立 QA `b1b1b15` 验证，23 项定向通过，旧 HowToCook 60 条与 351 条产物四类文件哈希均一致；`T06-WIKI-QA-001` 关闭。主分支集成版本 `3e5e4e4` 在隔离 SQLite 上重跑 12 条，10 条可清洗、10 簇、45 对待审，豆浆因多配方、皮蛋豆腐因单步骤隔离。产物在 `finetuning/data/wikibooks-clean/t06-wikibooks-3e5e4e4/`。当前开放的真人阈值复核与签收属于原 HowToCook 校准，本批未用于训练。[独立复测报告](../../../finetuning/reports/qa/t06-wikibooks-format-retest-e35e8eb.md)

清洗后可配对的跨发布者同名菜谱共 7 对，已生成独立本地表 `finetuning/data/reviews/t06-cross-publisher-worksheet.csv` 和配对队列。左右分别为 HowToCook 与中文维基教科书，逐条核对原文 SHA-256。清洗文本相似度 0.001978–0.014641，全部远低于 0.88。这批可用于检查同名异做法，不作为阈值附近样本。皮蛋豆腐仍隔离。24 对历史补充表当前未填写。

24 对历史补充审核的本地差异文件为 `finetuning/data/reviews/t06-howtocook-history-difference-guide.csv`。逐行对齐原文，只显示增删改的行并保留原文行号，可在对照网页中打开。24 个配对编号与全文表顺序一致；需要上下文时查看同编号全文，最终判断填回全文表。

历史补充表的 24 个配对均通过 CSV 与队列身份对照，两侧原文 SHA-256 和相似度逐条重算一致。可用 `import_pair_reviews.py` 对补充队列导入真人判定，再用 `recipe_distillation.calibration.calibration_counts` 计算文本阈值的误合并与漏合并；正式报告命令仍绑定原始冻结清洗队列。补充表当前判定为 0 条，未执行真人阈值统计。

将固定 351 条 HowToCook 清洗正文和 Wikibooks 10 条通过记录放在一起，使用现有 `cluster()` 以 0.88 重算 64,980 个配对。3,510 个跨发布者配对中，精确重复、达到阈值、通过传递关系进入同簇的计数均为 0，最高相似度 0.020559。输入清洗文件的 SHA-256 和最高分配对保存在本地 `finetuning/data/reviews/t06-cross-publisher-cluster-audit.json`。此结果只说明当前两批在现有算法下的聚类行为，跨发布者近重复仍缺真实人审样本。

## 臺東區農業改良場输入兼容性

将该机构已复核的葱油饼及三条近名候选导入新 SQLite，按现有 `t06-1.1` 清洗。4 条全部因 `missing_ingredients` 隔离，原因是网页纯文字正文使用「材料：」「作法：」及编号步骤，旧模式要求 Markdown 标题。复现输出在 `finetuning/data/ttdares-clean/t06-ttdares-63069c7/`。DEV 已在独立树开始兼容修复。T05 已确认原材料缺主料的京醬肉絲蔥未纳入本批输入。

DEV 在 `1daa0a7` 实现四个已核官网页面的纯文字格式识别，检查有内容且带用量的材料区，以及至少两条连续的编号料理步骤。版本为 `t06-1.2`。独立开发库试跑 4 条均可清洗，原文与清洗后哈希核对一致；京醬肉絲蔥 4055 在单独试跑仍隔离。DEV 定向与旧清洗测试共 27 项、Ruff 通过。固定版本已进入独立复测，未合入主分支。

独立 QA 在 `1daa0a7` 的临时五条输入得到 4 可用、4055 隔离，原文与清洗哈希核对一致，旧 HowToCook 60/351 与 Wikibooks 12 条各自四类产物与基线逐字节一致。定向 31 项通过。QA 发现只有含数字的分类标记、未展开模板或导航标题也可能被误判为材料，登记 `T06-TTDARES-QA-001`。该版本暂未集成，已交 DEV 修复。

修复 `bf02302` 经独立 QA `03400be` 验证，40 项定向及 Ruff 通过，旧三批产物哈希一致，`T06-TTDARES-QA-001` 关闭。主分支 `b30cbee` 在新隔离副本重跑 4 条，4 条通过、4 簇、6 对待审，输出在 `finetuning/data/ttdares-clean/t06-ttdares-b30cbee/`。4055 未列入已核 URL，隔离由格式路由实现，正文缺主料由先前独立来源复核确认。该批不可训练，原有阈值待真人校准。[独立复测报告](../../../finetuning/reports/qa/t06-ttdares-format-retest-bf02302.md)

在 0.88 下合并重算 HowToCook 351、Wikibooks 10、臺東區農業改良場 4 条正文，共 66,430 对。4,954 个跨发布者配对中没有精确重复或同簇配对，最大相似度 0.035623。输入文件哈希和统计见本地 `finetuning/data/reviews/t06-three-publisher-cluster-audit.json`，不作为真人校准。

[历史修订来源索引](../../../finetuning/provenance/t06_howtocook_history/manifest.json)保留 24 个配对的固定 Git 修订、左右正文 SHA-256 与队列哈希。用上游 Git 对象独立于 CSV 重新读取 48 个版本，字节哈希全部相符。只提交来源元数据，不含正文或真人判定。本次核对时补充表仍为 0/24。

历史补充队列带左右原文 SHA-256。导入器 `f27af87` 要求两端哈希成对出现，逐字节核对已填判定行；无哈希的旧队列保持兼容。独立 QA 确认单侧哈希、任一侧改文均拒绝且无输出，`T06-REVIEW-QA-001` 关闭。定向 12 项通过，未动真人审核文件。

检查 T08 正式校准证明入口时发现，原校验重算了误合并、漏合并计数，却没有核对两类样本是否都存在。全为 `different` 时，漏合并计数会是 0，但漏合并率无分母。已安排独立开发与复测，正式入口需区分两类均有证据与只有一类；离线报告继续支持如实输出部分样本。历史补充表与原冻结队列的证据绑定方式仍待确定，本轮不更改队列或阈值。

`3de4330` 经独立快照复测，T06/T08、T11/T23 邻近回归 47 项通过、2 项因模型环境跳过。全阴性与全阳性签收格式均拒绝，同时含两类的合成证明可通过结构校验，离线单类报告继续输出无分母指标。修复集成 `0263e6e`。真实阈值和签收仍未完成，没有发起真实教师或付费调用。

Decision-019 的准备工具 `0f0f470` 经独立快照实跑验收，6 项定向通过。历史原文、队列相似度、固定来源清单或原库正文遭改动时，均拒绝且不发布输出。已集成 `1c546f9`。主分支实际准备目录为 `finetuning/data/t06-calibration/howtocook-history-124-v1/`，含 124 对配对、104 条清洗记录、24 对历史映射和独立 SQLite。原 100 配对及 60 清洗记录逐字节保留为前缀。[新版来源索引](../../../finetuning/provenance/t06_howtocook_history_124/manifest.json)由实际目录生成，记录对应文件和原始输入哈希。历史条目的 SQLite 时间表示本地物化时间。产物未导入补充人工判断，未签收。

未签收汇总工具 `41e2d4c` 经独立快照验收，11 项定向通过；使用真实空白表保留原 100 条决策字节，临时合成判定验证历史身份映射，历史队列、原文或原决策遭改动时拒绝发布。主分支集成 `0647e3d`，实际运行的报告保存在 `finetuning/data/t06-calibration/howtocook-history-124-unsigned-v1/report.json`。当前状态 `INCOMPLETE_HISTORY_REVIEW`，已审 100 对、历史待审 24 对、漏合并率无分母，阈值未选择、未签收。汇总命令为 `finalize_versioned_calibration.py`，回收后应写入新版本目录。

回收补充表后，在仓库根目录运行以下命令。将 `--history-worksheet` 指向实际填写的 UTF-8 CSV，并为每次汇总使用新的输出目录。报告可复核阈值与两类错误计数，正式证明仍需要人工签收。

```bash
recipe_base=finetuning/data/main-clean/howtocook-0ef484a-v1
recipe_review=finetuning/data/reviews
recipe_calibration=finetuning/data/t06-calibration
PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python \
  finetuning/scripts/finalize_versioned_calibration.py \
  --prepared-dir "$recipe_calibration/howtocook-history-124-v1" \
  --original-manifest "$recipe_base/manifest.json" \
  --original-clean "$recipe_base/clean.jsonl" \
  --original-queue "$recipe_base/review_pairs.jsonl" \
  --original-decisions "$recipe_review/t06-howtocook-0ef484a-decisions.jsonl" \
  --history-manifest finetuning/provenance/t06_howtocook_history/manifest.json \
  --history-queue "$recipe_review/t06-howtocook-history-queue.jsonl" \
  --history-worksheet "$recipe_review/t06-howtocook-history-worksheet.csv" \
  --output-dir "$recipe_calibration/howtocook-history-124-unsigned-v2"
```

对真实冻结的 124 对校准库和当前 100 条负例决策，在临时数据库副本上直接离线验证 T08 校准入口。来源清单与队列校验通过后，入口因缺少另一类真实判断而按预期拒绝。未生成正式签收材料，也未调用教师模型。

2026-12-09 用户确认 24 对历史版本均为相同菜谱，补录五处空白。保留提交原表，确认副本沿用上一批审核者 ID，缺失时间记录本次确认后的导入时间。实际汇总产物为 `finetuning/data/t06-calibration/howtocook-history-124-unsigned-v2/report.json`，124 对全部导入。旧阈值 0.88 对 100 对不同样本误合并 0，对 24 对相同样本漏合并 17；报告列出的 0.6053385 和 0.863309 在这批样本上均为两类错误 0。该结果仅覆盖已审核队列，仍待选择与签收。

用户确认采用 `0.863309` 并签收。签收证明写入 `finetuning/data/t06-calibration/howtocook-history-124-unsigned-v2/signed-proof.json`，记录本次确认时间，沿用审核者 ID。使用 T08 实际入口对冻结 SQLite 进行离线校验，124 对计数一致、104 条清洗源验证通过，0 误合并、0 漏合并，仅代表本次已审核队列。
