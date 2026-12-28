# T10：人工审核与金标准集

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：工具通过。v11 有 5 个来源版本、156 个待审字段，正式 Gold 0 条，目标 300–500 条。
- 范围：首版。
- 前置任务：[T06](./clean-deduplicate.md)、[T07](./output-contract.md)、[T09](./semantic-validation.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

形成 300～500 条高可信评测样本及可复用审核准则。

## 实现方案细节

1. 分层抽取正常、噪声、缺信息、连续操作和未见菜名样本；审核原文与结构化输出的对应关系。
2. 至少 20% 双人独立标注并仲裁分歧；记录食材边界、单位等价、依赖必要性和估计策略。
3. 为字段级错误保留解释；若关键类别一致性不足，先修订规范再定版。
4. 金标准只用于评测，不回流训练，也不作为检索答案示例；后续公开失败样本如用于训练，必须从测试集移除并升版。

## 交付物

- 审核规范和仲裁记录。
- 冻结金标准快照。

## 验收准则

- [ ] 真实定版金标准 0 条，距 300–500 条硬门槛仍有缺口；离线工具能逐条报告来源、分层、审核者与缺口。
- [ ] 真实双人审核 0 条；工具按 `ceil(0.2 × accepted)` 重算并要求关键依赖/连续组分歧逐项仲裁。
- [x] 审核记录格式要求成功 Recipe 的食材、数量单位、时间、关键边和连续组逐字段标注；资料不足及需人审的 T01 非成功结果保留 status/error，不伪造 Recipe。真实审核表尚未填充。
- [x] 实际验证和未通过项见下。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-19；独立 QA 待验收。
- 配置及数据版本：审核记录 `t10-1.0`，T01 请求/结果契约 `1.0`、T07 输出 `1.0`、T09 规则 `t09-1.0`。所有测试文本和审核声明均自编，仅验证格式与关卡；不是真人记录。
- 验证命令与结果：初版 `test_gold_review.py` → 11 passed、全量 `finetuning/tests` → 162 passed、Ruff 全范围通过；独立 QA 另发现 T10-QA-001/002 阻断，DEV 已补 attempt 真实模式与候选各元数据/原答案绑定、要求分歧使用 `critical_disagreement` 且 retain/drop 与最终标签一致。修复后 `PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_gold_review.py finetuning/tests/test_teacher.py` → 43 passed；`finetuning/.venv/bin/ruff check finetuning/src/recipe_distillation/teacher.py finetuning/src/recipe_distillation/gold_review.py finetuning/tests/test_gold_review.py` → All checks passed；独立 QA 复测待执行。用自编 `/tmp/t10-cli-smoke/` 的空外部记录运行 `review_gold.py ... audit` → `accepted_records:0`、缺 300–500 和五类分层；同输入运行 `... freeze --output-root /tmp/t10-cli-smoke/gold --version empty-v1` → exit 2 `gold freeze blocked`，未产生 gold 目录。未生成真人审核记录或金标准快照。
- 产物链接：[审核与单位/依赖准则](../../../finetuning/REVIEW_GUIDELINES.md)、[审计/冻结规则](../../../finetuning/src/recipe_distillation/gold_review.py)、[非交互命令](../../../finetuning/scripts/review_gold.py)、[自编测试](../../../finetuning/tests/test_gold_review.py)、[命令说明](../../../finetuning/README.md#t10-external-reviews-and-gold-freeze)。
- 已知限制与后续动作：初版工具验收时，T06 真人去重审核、T08 真实教师配对与 T10 真人金标准均为 0。审核者身份、独立性和外部输入来源真实性由外部人工流程负责；代码核对声明、原文哈希、T06 family、LIVE 教师 attempt/候选内在一致性、T07/T09 规范与每项仲裁，不会自动认定人已审。旧 `teacher_attempts` 行新增 `transport_mode` 后为 NULL，必须重新生成可追溯 LIVE attempt，不能仅改 envelope。T10-QA-003 的 audit→freeze 文件变化已用已审核字节 SHA-256 在创建 gold 目录前拒绝，QA 已复测通过。T10-QA-004 的 name-only 分层夸大已增适用性核对：无正文不可充 normal/noisy/continuous，`insufficient` 与 T01 状态匹配；连续样本须有已审 group 指标。对有正文的 noisy+incomplete_source 保留合法组合，避免把噪声误限为混排；独立 QA 复测待执行。真实字段一致性、误拒和金标准覆盖未测。冻结结果只用于评测，来源与 family 应在后续训练/RAG 答案示例中排除；若旧 gold 失败例进入训练，必须新建 gold 版本移出，旧版本不覆盖。

## MAIN组件验收记录（2026-11-19）

- DEV最终版本`0ffcef4`；独立QA`4363bab`；MAIN集成`f472f92`。
- T10-QA-001～005全部关闭；T10/T08定向103 passed，Ruff通过，详见[最终报告](../../../finetuning/reports/qa/t10-final-retest-0ffcef4.md)。前述开发阶段“待验收”记录为历史，本段为最新组件状态。
- 真人Gold、双审、仲裁、T06校准与LIVE教师候选均0；工具验收不勾选真实300–500/20%门槛，也不代表下游排除消费者已验收。


## 当前真实数据前置核对

原队列已回收 T06 的 100 对真人去重判定，全为不同菜谱，阈值未签收。只读检查当前 60 条 HowToCook 校准库、351 条 HowToCook 扩展库与 12 条 Wikibooks 隔离库，三库所查均无教师尝试表和教师候选表。固定清洗记录可用于整理候选来源，但不能提供 T10 所需的逐字段候选、LIVE 回执或双人审核证据。当前真实 Gold 仍为 0，冻结未运行，保留 T06、T07、T09 前置和 300–500 条及至少 20% 双审门槛。

已对首条真实 Ollama 候选的本地审核预览运行 T10 实际 LIVE 回执绑定函数，按 SQLite 原始回答重放出规范结果并通过核对。在内存分别改动提示哈希、响应模型、token 用量或规范结果时长，四项均被拒绝，原始库只读。回执在 `finetuning/data/reviews/t10-ollama-first-candidate-provenance-check.json`。本轮未填人工判定或冻结金标准。

离线对照页 `2f77939` 可直接打开 `finetuning/app-teacher-review.html`，选择 `finetuning/data/t08-app-deepseek-initial/worksheets-duration-v1/` 内四份 JSON。左侧查看原文，右侧逐项记录判断、引文和备注，关闭前导出进度。恢复时先选同一批审核表，再导入进度。已核验四份表的回执、答案和原始回复与旧表一致，共 194 字段、16 条时长提示。页面已做 JS 语法检查，浏览器交互未验证。个人进度须经后续审计和仲裁，当前正式审批为 0。

逐字段进度核对 `6d42088` 集成至 `dc1454d`，独立 64 项通过。运行 `collect_app_teacher.py audit-progress` 时沿用生成审核表的回执、数据库、签收证明和预算账本参数，并用 `--progress` 传入网页导出的进度文件。每条回执分别核对。194 个空白项保持待审，调换字段被拒绝，未知结论送纠正。完整结果最多进入待人工签署，训练及金标准资格均关闭。

- 已核验最新人工进度 1797260388394，4 份回执及 194 个字段身份均匹配。193 项已判定（100 项原文支持、92 项授权估计、1 项不支持），北非蛋中火热油的名称留空。原文引文和估计说明缺失，且 82 项授权估计未被教师标记。纠正草稿移除备料用碗及关联占用后通过 App 解析和调度，保留原始记录，待复核。审核产物在 `finetuning/data/t08-app-deepseek-initial/review-audit-1797260388394/`。正式签署、Gold 和训练入库均为 0。

- 人工进度 1797260388394 的独立引文草稿已生成，路径为 `finetuning/data/t08-app-deepseek-initial/review-audit-1797260388394/evidence-draft.json`。74 项原文支持判断附上候选引文，另 1 项空白判断的参考原句见 `evidence-provenance.json`。逐字段核对确认原判断及备注未变。草稿审计剩 37 项待补、83 项需核对，纯菜名记录可进入人工签署。草稿中的引文由工具补充，尚未经审核者确认。

- 已为教师明示且人工判定允许估计的 10 项生成带“自动草稿”标识的说明，文件 `finetuning/data/t08-app-deepseek-initial/review-audit-1797260388394/evidence-and-notes-draft.json` 可用审核页恢复。草稿审计仍有 27 项待补充、83 项需纠正或核对。原始人工判断及导出文件保持原样。

- 食材引文建议工具 `dff2fec` 经独立 107 项测试及 10 个用量反例验证，修复了按份用量和备选区间被截断的问题。打开审核网页后选择 `worksheets-76/` 的 73 份表，再恢复同级 `ingredient-quotes-73.json`，可核对 1,530 条逐字引文建议。全部判定为空。

## 2026-12-15 分批复核准备

本地 finetuning/data/t08-app-deepseek-initial/review-packs-v1/ 下有 15 个独立包。用 finetuning/app-teacher-review.html 每次打开一个包内 sheets 目录下的全部 JSON，再导入同包 quotes.json。已有个人进度时优先恢复个人导出。每包单独导出保存。已逐字节比对 73 份原表，9,070 项均未判定，1,530 条引文建议保留。

## 2026-12-15 逐字段签署

T10 逐字段签署开发 ec2033c、5c1c2d0，集成 08ad5d2、56bb199。独立 QA 和主分支分别运行 PYTHONPATH=backend:finetuning/src .venv/bin/python -m pytest -q finetuning/tests/test_app*.py，均 116 项通过。另独立验证 73 份未审草稿和 6 种签署篡改均被拒绝。重新核验 1797260388394 原导出，111 项待补、83 项争议。引文及说明草稿仍有 37 项待补（含 10 项自动草稿）、83 项争议。仅纯菜名草稿具备提交签署的条件。实际签署及 Gold 均为 0。

沿用 `collect_app_teacher.py audit-progress` 的原始回执、来源库、证明、账本、修复父链和进度参数。仅在审核者本人核实每条引文、替换自动草稿备注并确认无争议后，才能用 `sign-review` 加 `--reviewer`、`--confirm-human-review` 和 `--confirm-progress-sha256`（刚才审计返回的 progress_sha256），将单条输出另存。用 `verify-signoff` 带相同证据、进度、审核人和 `--signoff` 文件重新核验。保留签署时的整份进度快照，任何一行变化都会改变进度摘要。旧版 export-reviewed 仅有摘要审批，不能替代签署。

## 2026-12-15 修订与重新审核

T09/T10 纠正入口 d0d3e0b 集成 e5d0538，独立 118 项通过。Chromium 实测展示原值、新值和删除项，拒绝混入同一回执不同修订。3 份本地候选修订补 81 个估计标记，北非蛋另移除备料碗和额外占用。米饭和北非蛋默认厨房可排，蛋挞仍需烤箱。两模型完整掩码预检最长分别为 3295 和 3147 token。未替人工确认，正式签署仍为 0。

T10-QA-APP-ALIAS-001 经 e6833d5、f727206 修复并集成至 5a8d584。独立和集成 App 回归各 129 项通过，另独立验证 9 个边界。78 份真实表共 799 步，7 份的 57 个任务 ID 标记修正后减少 26 项误报，31 项转为缺备注。余 656 项提示，339 项缺备注、307 项需核实时长来源、10 项缺估计标记。非标准标记不自动展开。

当前使用 `finetuning/data/t08-app-deepseek-initial/review-packs-v2/`，15 包的 73 份表和 9,070 个字段均已对照进度复核。03、04、06、08、09、13、14 包各更新一份时长提示。原始答案未变，可恢复原进度。V1 仅留档。

沿用原回执和账本参数，运行 `collect_app_teacher.py correction-template`。核实完整 answer、填写 editor 和修正依据 reason。首批 3 份建议在同级 `corrections-v1/templates/`，编辑人留空、原因标明自动草稿，需人工核实替换。生成新表时向 `review-worksheet` 传入 `--correction 修正文件.json`。单独打开新表，重新逐项审核。后续 feasibility、audit-progress、sign-review、verify-signoff 均传同一修正文件。任何修正均不沿用旧判断和签署。

## GPT-6 Luna 初审

2026-12-16 GPT-6 Luna 分批初审 78 份 App 回执，MAIN 复核整理后 28 份优先纠正、35 份建议复核、15 份未见明显问题。189 处引文均可在对应原文中逐字找到。按菜谱筛查，未逐字段签署，不计入真人双审、Gold 或训练集。

本地报告位于 `finetuning/data/t08-app-deepseek-initial/luna-review-78.html` 及同名 CSV。Chromium 已验证分级、菜名筛选、原文和模型答案展开与引文高亮。报告中的优先纠正包含来源冲突，需核实后决定如何改动。

- 优先纠正（28 份）包括太阳蛋、排骨苦瓜汤、勾芡香菇汤、半成品意面、凉拌金针菇、可乐炒饭、凉皮、微波炉蛋糕、葱油拌面、口水鸡、粉蒸肉、凉拌木耳、猪肉烩酸菜、西红柿牛腩、冷吃兔、卤菜、响油鳝丝、空气炸锅羊排、冬瓜酿肉、魔芋蛋糕、印度烤饼、糖醋鲤鱼、宫保鸡丁、烤鱼、老式锅包肉、田螺酿、煮锅蒸米饭、意式香肠北非蛋。
- 建议复核（35 份）包括微波炉荷包蛋、电饭煲蒸米饭、凉拌油麦菜、微波炉蒸蛋、蒜蓉空心菜、凉拌黄瓜、油焖大虾、速冻水饺、昂刺鱼豆腐汤、黄焖鸡、农家一碗香、凉拌鸡丝、清炒花菜、水煮鱼、上汤娃娃菜、咸肉菜饭、咖喱炒蟹、地三鲜、阳朔啤酒鱼、凉粉、干煎阿根廷红虾、日式肥牛丼饭、青椒酿、乡村啤酒鸭、小龙虾、吐司果酱、豆角焖面、完美水煮蛋、中式馅饼、利提巧卡、煎牛排、印度焖饭、水煮肉片、基础牛奶面包、葱油桂鱼。
- 未见明显问题（15 份）包括小米粥、朱雀汤、乾隆白菜、凉拌莴笋、排骨山药玉米汤、凉拌豆腐、微波葱姜黑鳕鱼、奶油蘑菇汤、炸薯条、空气炸锅鸡翅中、冬瓜桑拿鸡、山药南瓜炖鸡汤、鲣鱼海苔玉米饭（正文）、鲣鱼海苔玉米饭（仅菜名）、懒人蛋挞。

### 2026-12-20 正式候选证据准备

DEV 08e8b70、集成 d92989e。独立 QA 3 项通过，三个 SQLite 数据库只读核验原文、T06 清洗清单及家族、T08 真实回执并重跑 T09。旧版 t09-1.0 得到 6 份可复核记录、1 份隔离，快照位于 finetuning/data/reviews/t10-candidates-v10.json。

候选按来源 ID 和版本分为 5 组，涉及昂刺鱼豆腐汤、手抓饼、印度烤饼和青椒酿两个历史版本，共 4 个家族。昂刺鱼豆腐汤同一任务 6d96e513 在两个库保存了相同输出。7 笔记录合计 6 个任务；reviewable_candidates 是记录条数，不能当作可冻结来源数。全部属于 retrieve_by_name。对照当前工程集，5 组清洗文本与 2,000 条训练输入的字符三元组最大 Jaccard 为 0.0297，与 16 条验证输入为 0.0102。该筛查不证明没有同菜变体，手抓饼等仍有相近菜名。

这些数据未填人工审核、未签署，不能直接传给 review_gold.py 作为 ReviewRecord。正式有效 Gold 仍为 0，至少要 300 条，其中至少 60 条双人独立审核。即使本批 5 个版本全部符合要求，也还需至少 295 条不同输入并满足五类分层。没有发出新教师请求。

```bash
D=finetuning/data
T=$D/t06-calibration/howtocook-history-124-v1
PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/prepare_gold_candidates.py --database "$D/t08-ollama-fixed-2d0cf56/sources.sqlite" "$D/t08-deepseek-soup-line-pilot/sources.sqlite" "$D/t08-paired-run-v1/sources.sqlite" --clean-file "$T/clean.jsonl" --t06-manifest "$T/manifest.json" --output "$D/reviews/t10-candidates-v11.json"
```

输出必须为新文件，重复运行时另选文件名。

2b46cb6 重放生成 t10-candidates-v11.json，7 条记录含 6 条 semantic_pass 和 1 条 review_required，0 条隔离。独立 QA 和主分支各 71 项通过。两个青椒酿版本属于同一菜谱家族，最终仍为 5 个版本、4 个家族，未签署任何审核意见。

### 2026-12-20 分层字段复核表

开发 ff40514，集成 fcb5351。将上一节命令中的 prepare_gold_candidates.py 替换为 export_gold_evidence.py，输出改为 `finetuning/data/reviews/t10-evidence-v11.csv`。实际 SHA-256 为 a278ac9639337bc4471a9f9296b2c6fadc7acb0a46793a2fd546e80da230ac97。独立 QA 8 项通过，主分支 T09/T10 定向 79 项通过，三库实际输出与独立 QA 逐字节一致，156 条引文和原文行号、偏移已逐项重算。

本表仅覆盖分层路线。6 份不同答案有 66 个食材名、66 个用量、22 个时长、2 条已有依赖。8 个时长是从区间中选的估计值。5 份多步骤答案完全未列出依赖，对应 133 行提示。不要将这些提示当作 133 个错误。两份青椒酿共 64 行，须按来源版本分别核对。

保留 CSV 原有列及顺序，对照原文完整做法，在“人工判断”填写正确、需修改或不确定，在“备注”写明依据和遗漏。缺失依赖可写在相关时长行，例如指出哪个操作必须等待哪一步。表内的候选值及估计原因不是审核结论。CSV 仅用于工作记录，不会自动签署。正式记录还需提供审核人、时间、独立性、分层、修订及仲裁依据，按 ReviewRecord 进行审核。

### 2026-12-20 复核表读回与双审校验

DEV 50b1345、集成 7a31b8f，独立 QA 9 项通过。复核表可以整行排序，不可修改表头与证据列。以真实三库重新生成只读字段并核对后，原始表 156 行均空白，133 行需核对依赖、23 行所在候选有 T09 未决项、64 行需区分版本，提示存在重叠。仅一条依赖本身带 T09 顺序提示。首次审计保存为 t10-evidence-v11-audit-initial.json。再次导入请使用新输出名。

```bash
D=finetuning/data
T=$D/t06-calibration/howtocook-history-124-v1
PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/audit_gold_evidence.py --database "$D/t08-ollama-fixed-2d0cf56/sources.sqlite" "$D/t08-deepseek-soup-line-pilot/sources.sqlite" "$D/t08-paired-run-v1/sources.sqlite" --clean-file "$T/clean.jsonl" --t06-manifest "$T/manifest.json" --worksheet "$D/reviews/t10-evidence-v11.csv" --output "$D/reviews/t10-evidence-v11-audit-next.json"
```

DEV c47aebe、集成 dfad2d7。用临时单条无来源测试记录对照，正常两人审核计入 1 条，空白身份、同人 ID 两侧加空格、仲裁晚于定版原先均错误计入 1 条，修正后均为 0。QA 独立复现验证通过。首轮集成定向 94 项通过、1 项失败，原有逐条 double_reviewed 的提交数量含义与新逻辑发生冲突，见 T10-QA-COUNT-003。模拟记录未写入真实评测。

T10-QA-COUNT-003 由 19c8fde 修复，集成 f9a894b。逐条 double_reviewed 表示收到至少两份意见，distinct_reviewer_count 表示去掉身份首尾空白后不同审核人的数量。汇总只统计通过所有校验的记录，重复身份不会进入有效双审。T10-QA-IDENTITY-001、T10-QA-TIME-002、T10-QA-COUNT-003 均通过复测并关闭。独立 QA 与主分支各 95 项通过，原有 QA 文件未修改。三种异常临时记录均未计入，正常双审对照通过。真实表仍为 156 个空白，没有新签署或正式 Gold。

### 2026-12-21 来源预筛（仅隔离）

按清单 SHA-256 和行数核验 public-pool-clean/howtocook-351-v1、t06-calibration/howtocook-history-124-v1 的 clean.jsonl 及 app-2k-v1/pack-v1 两个切分。351 条中 80 个 source_id 已在校准库，另 23 个标题与工程包相同，余 248 个标题。标题取 Markdown 首行去井号和末尾“的做法”，NFKC、小写并只保留字母数字。用 cleaning.ngrams 对清洗全文及工程包用户消息做三元组 Jaccard 比较，707,616 对最大 0.050773。明细保存在本地 reviews/t10-howtocook-screen-local.json。

这 248 条没有绑定现有签收快照，不能借用原有证明。粗筛不能排除别名、改写或其他历史用途，也没有教师标签和人工定版。正式 Gold 仍为 0。

DEV 13b45c3，集成 ec33a45。独立及集成各 3 项通过。根 .venv 缺 transformers，comparison 环境重算清单不符。固定 finetuning/.venv 后 DEV、QA、MAIN 三份报告逐字节一致。复现时用新输出路径。

```bash
PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python finetuning/scripts/audit_app_reserve.py --root finetuning --output finetuning/data/reviews/t10-reserve-13b45c3.json
```

2,227 条回执重放出 2,034 条合格，原训练 2,000 条和验证 16 条均逐条一致。18 条剩余记录与本地 App 切分和预测没有发现精确交叉，含 16 条曾进入未发布预筛表。报告记录 15 个对照文件及预筛文件的合计哈希条目。另按 record_line 回查 source_id 和正文，与原切分比较最大三元组 Jaccard 0.068493，18 条内部最大 0.032258。不能证明语义独立、授权或正式评测资格。未并入 v11 或发布。

### 2026-12-21 离线字段审核页

DEV e2c253f，集成 bc4fff7。打开本地 finetuning/data/reviews/t10-review-v11.html，左侧切换原文与清洗文本，右侧逐字段选择正确、需修改或不确定。遇到分歧，在备注写依据和漏项。换组前确认菜名、版本和模型，关闭前导出 CSV 备份。浏览器草稿按工作表哈希区分，不同审核人请使用独立浏览器配置，勿共享草稿。使用上文 audit_gold_evidence.py 读回导出文件。页面含来源全文，仅本地使用，不签署或冻结数据。

```bash
D=finetuning/data/reviews
PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/render_gold_review.py --report "$D/t10-candidates-v11.json" --worksheet "$D/t10-evidence-v11.csv" --output "$D/t10-review-v11.html"
```

独立 QA、开发与主仓 HTML 一致。Chromium 临时配置检查 6 组、156 项、原文和清洗切换、刷新保存与下载。含引号换行的临时备注和一项“不确定”导出后通过 audit，剩余 155 空白，未将测试决定写回原件。

### 2026-12-23 AI 工程初审

按用户委托核对 6 组 156 个字段。finetuning/data/reviews/t10-evidence-v11-ai.csv 和 t10-review-v11-ai.html 保留逐条理由。使用上述三库命令读回 t10-evidence-v11-ai-audit.json，139 项正确、13 项需修改、4 项不确定。时间对应的步骤缺必要前置时，在时长行记录修订意见，不代表秒数错误。两个青椒酿版本的老抽、淀粉总量与分步用量存在歧义。原表未覆盖的料酒、调汁用水等漏项写入相关备注。AI 初审仅验证工作表链路，未填真人身份，未签收、冻结或用于训练。[工程汇总](../../../finetuning/reports/app-2k-ai-review-v11.json)

### 2026-12-23 T10-QA-DUPKEY-002

DEV aedac0d，集成 f085415。T08 教师回答、T10 LIVE 复核与 T19 对账统一拒绝重复键、非有限值与过深嵌套，保留失败调用费用。独立 112 项通过。真实三库 AI 表读回与原报告字节一致，156 个字段均保留，仍未人工签署。
