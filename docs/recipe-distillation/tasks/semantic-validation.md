# T09：标签语义校验与调度难例

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：T09离线工具组件已独立QA通过；真实实验/人审门槛未完成，整项BLOCKED。
- 范围：首版。
- 前置任务：[T07](./output-contract.md)、[T08](./teacher-pipeline.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

拒绝格式正确但含幻觉、错误依赖或资源建模问题的标签。

## 实现方案细节

1. 复用 Pydantic、DAG 和引用校验；增加 evidence 存在性、明示数字一致性、资源枚举及重复占用检查。
2. 连续组要求明确操作依据，检测提升外部依赖后成环；不要把原文相邻等同必须连续。
3. 建立黄焖鸡香菇未泡好、米饭浸泡、锅具跨步骤占用等案例；用可控厨房做调度冒烟。
4. 区分标签无效与厨房资源不足：后者不直接认定菜谱错误；不确定语义进入人工复核而非静默修正。

## 交付物

- 语义规则与回归案例。
- 校验结果和隔离队列。

## 验收准则

- [x] 自编 fixture 中有环、未知引用、数字/单位无依据、设备枚举、hold/task 重复占用及错误连续组均被拒绝；真实教师分布未验证。
- [x] 现有 OR-Tools 调度器回归验证被动泡发与独立备料可重叠，热锅组开始前外部泡发完成，跨步持锅阻止其他炒锅任务重叠。
- [x] 版本化队列输出逐条稳定错误码、字段路径、证据、去向和独立可行性；人工误拒率明确 `NOT_MEASURED`，自编 fixture 比率不作为真实质量。
- [x] 实际验证与限制见下。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；独立 QA 待进行。
- 配置及数据版本：T09 规则 `t09-1.0`，输入为 T08 `t08-1.0` 候选与 T07 A/B `1.0`，调度案例全为自编文本/任务。无真实教师标签，无自动 approved 或训练资格。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_semantic_validation.py` → 12 passed；全量 `finetuning/tests` → 147 passed；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。使用 `/tmp/t08-cli-smoke/teacher.sqlite` 的自编 SIMULATED 候选运行 `validate_candidates.py --database /tmp/t08-cli-smoke/teacher.sqlite --output-root /tmp/t09-cli-smoke --version self-authored-v2` → 1 条 `review_required`、2 个 `dependency_relation_uncertain`、可行性 `feasible`、`training_eligible:false`；输出仅为烟测，不是实际数据通过率。
- 产物链接：[规则](../../../finetuning/src/recipe_distillation/semantic_validation.py)、[队列工具](../../../finetuning/scripts/validate_candidates.py)、[回归](../../../finetuning/tests/test_semantic_validation.py)、[工具说明](../../../finetuning/README.md#t09-semantic-validation)。烟测文件在忽略的 `/tmp/t09-cli-smoke/self-authored-v2/`。
- 已知限制与后续动作：T08 真实 100 对教师配对及 T06 真人校准仍未执行；本规则仅对明示证据做保守判断，隐含依赖/连续性不可靠时进人工复核。真实教师通过率和人工误拒率 `NOT_RUN`，需 T10 真人审核后测量；厨房资源不足被单独记录，不作为标签无效。现阶段不能从 T09 队列打包训练数据。

## MAIN组件集成记录（2026-11-19）

- 固定开发版本：`62dec22`；最终独立QA：`9e6c3b5`，前置QA修复记录见`f323e81`/`ad5ba10`；已集成至`a505ac0`。
- T08/T09最后修复定向74 passed，Ruff通过；未把Mock、自编证明或代理检查计为真实教师试验/真人审核。所有已报告T08/T09工具缺陷已关闭。
- 实测范围为自编调度/语义反例与队列工具；真实教师候选通过率/误拒率未测。未知版本与来源错配逐条隔离，不能静默丢记录。

## App 导入首条真实回复复核

T08 试采回执 `finetuning/data/t08-app-deepseek-initial/first.json`。原文给出总计约 40 分钟、实际动手约 5 分钟，未分别给出拌玉米及放海苔碎的用时。教师为这两步分别给出 60 秒和 30 秒，`estimated_fields` 只标出了份数和煮饭步骤。依 App 提示词，缺失的时长可以保守估计，但须在 `estimated_fields` 和步骤备注中注明。该样本需补审，当前训练资格为否。此记录只涵盖这条回执的用时检查，不能用于计算全量语义通过率。

`three-times.json` 的意式香肠北非蛋通过 App 解析。备料及多步没有单步时间，教师在 `estimated_fields` 标记了其中若干步，但未标注加热油的 60 秒，步骤备注也未标明这些时长属于估计。另有两步采用原文明示区间中值，其中焖蛋被标为估计，需统一核对标记口径。保留待审，未批准入库。

`two-times-repair.json` 的懒人蛋挞经修复后通过结构校验。预热 600 秒符合原文，烘烤 900 秒处于原文 10–20 分钟范围。灌蛋挞液的 120 秒和检查出炉的 30 秒缺少原文单步时间，两步均未标注估计，暂不批准入库。

App 时长审核提示 `ad47662` 独立 56 项通过，集成至 `cc3ab17`。现有 4 份审核表生成 16 条待核提示（玉米饭 2、北非蛋 10、蛋挞 4、菜名 0），详见 `finetuning/data/t08-app-deepseek-initial/duration-review.json`。提示需回看原文，尚无人工结论。

离线对照页 `2f77939` 可直接打开 `finetuning/app-teacher-review.html`，选择 `finetuning/data/t08-app-deepseek-initial/worksheets-duration-v1/` 内四份 JSON。左侧查看原文，右侧逐项记录判断、引文和备注，关闭前导出进度。恢复时先选同一批审核表，再导入进度。已核验四份表的回执、答案和原始回复与旧表一致，共 194 字段、16 条时长提示。页面已做 JS 语法检查，浏览器交互未验证。个人进度须经后续审计和仲裁，当前正式审批为 0。

## 真实 App 菜谱的厨房调度检查

用 App 的 `parse_result` 分别解析原始回复和规范化答案，再用 T09 默认设备、1 名厨师和 2 秒求解上限调用 `generate_plan`。两种答案的结果一致。鲣鱼海苔玉米饭和意式香肠北非蛋都可排程。懒人蛋挞需要 1 台烤箱，默认厨房没有可用烤箱；仅将烤箱数量改为 1 后，两种答案都能安排全部 4 步。该项归为厨房资源不足。默认条件记录见 `finetuning/data/t08-app-deepseek-initial/scheduler-smoke-v1.json`。只返回菜名的回执没有烹饪步骤，排除在本项检查之外。

调度检查入口 `collect_app_teacher.py feasibility` 已于 `29f306e` 集成，独立 78 项通过。主仓库重放 4 份回执及 1 份追加烤箱配置，报告位于 `finetuning/data/t08-app-deepseek-initial/feasibility-29f306e/`。使用 `--capacities` 时提供完整的厨房设备数量表，未列出的设备按不可用处理。

- 批次 73 份菜谱分别调度原始和规范化答案，结果全部一致。默认厨房 59 份可排程、12 份资源不足、2 份在该配置下无解。逐条结果见 `finetuning/data/t08-app-deepseek-initial/batch-76-feasibility.json`。语义质量及人工审批仍待核查。

- 73 份中默认厨房不可排程的 14 份已逐项复核。5 份补烤箱、4 份补蒸锅、3 份补空气炸锅、完美水煮蛋补第二口锅后均可排。田螺酿的 3 个切配步骤各自持续占用刀和菜板至混馅，2 套仍不可排，3 套可排。将 6 处跨步骤占用改为仅在各自切配任务内使用后，纠正草稿通过默认厨房调度。该变更待人工确认。报告 `finetuning/data/t08-app-deepseek-initial/batch-76-kitchen-analysis.json` 和 `snail-resource-proposal.json`，原始回执保持原样。

## 2026-12-15 分批复核准备

78 份回执的原始及规范化答案排程结果一致。两模型均不超长且默认厨房可排的 54 份来自 54 个组（43 条正文、11 条修复）。其余 13 份长度合格的记录中，11 份缺设备、1 份该厨房无解、1 份仅返回菜名。另 11 份超长中 8 份可排。详见本地 review-triage-78.json。此分类仅安排复核顺序，不排除难例。

## 2026-12-15 修订诊断

T09/T10 纠正入口 d0d3e0b 集成 e5d0538，独立 118 项通过。Chromium 实测展示原值、新值和删除项，拒绝混入同一回执不同修订。3 份本地候选修订补 81 个估计标记，北非蛋另移除备料碗和额外占用。米饭和北非蛋默认厨房可排，蛋挞仍需烤箱。两模型完整掩码预检最长分别为 3295 和 3147 token。未替人工确认，正式签署仍为 0。

T10-QA-APP-ALIAS-001 经 e6833d5、f727206 修复并集成至 5a8d584。独立和集成 App 回归各 129 项通过，另独立验证 9 个边界。78 份真实表共 799 步，7 份的 57 个任务 ID 标记修正后减少 26 项误报，31 项转为缺备注。余 656 项提示，339 项缺备注、307 项需核实时长来源、10 项缺估计标记。非标准标记不自动展开。

### 2026-12-20 工程模型漏依赖排查

基于 ab19776 归档的 16 条 adapter.jsonl，逐条将 tasks 的 dependencies 当作无向边，检查连通分量。第 1、4、8、10、13、14 条存在孤立任务或断开的任务链。第 1、10 条同时触发资源释放顺序校验，已由 App 拦截。其余 4 条均通过解析和厨房排程。对照原文发现以下问题。

- 第 4 条豉油鸡的 start_cook 未等待 marinate，腌制一小时未约束开煮时间。
- 第 8 条炒年糕的 fry_celery 未等待 blanch。原文明示将焯好的年糕下锅。
- 第 13 条鲜贝柱的 fry_beans 未等待 wash_beans。原文明示洗净过水沥干后翻炒。
- 第 14 条白菜粉丝的 cut_garlic 未汇入最终步骤，且没有独立的腌制、炒肉步骤。

这些是人工复核候选，不能由连通性单独判错。独立配菜或无需汇合的流程也可能形成多个分量。禁止按原文顺序机械补边或直接删除任务。两千条教师训练答案中 20 条、16 条验证教师答案中 1 条存在多个分量。原始答案、预测和评测分数保持不变。验证集仅用于诊断，后续修正应在新样本上验证。

DEV 0ea055e，集成 47c653a。QA 单测 6 项通过，独立图计算与脚本逐组一致。主分支 T09/T19 新增测试合计 15 项通过。T09-APP-EDGE-002 保持开放。复现命令为 `PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/audit_app_dependencies.py --data finetuning/data/app-2k-v1/pack-v1 --evaluation finetuning/artifacts/app-2k-eval-v1`，结果已保存到评测目录 dependency-review.json。

### 离线逐条复核

DEV 0f3c677，集成 5b963d4。打开本地 `finetuning/data/reviews/app-2k-dependencies.html`，左侧核对原文，右侧看各组步骤是否必须互相等待。可跳转、备注并导出 JSON。刷新或关闭前需导出，重新打开后导入，版本或记录不符时保留当前进度。结果仅供工程排查，不回写标签，不签署 T10。

可先看第 4 项麻油鸡翅根（原训练第 478 行），腌制应等待处理翅根。第 14 项蛋黄玉米（第 1253 行），蒸制未等待启动蒸锅。第 8 项杂粮冰粥（第 827 行），有两条浸泡操作，需区分重复与拆分。另做蘸料、配菜和套餐可能允许独立进行。独立 AI 初审只是建议，未预填任何人工意见。

生成命令为 `PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/render_dependency_review.py --data finetuning/data/app-2k-v1/pack-v1 --evaluation finetuning/artifacts/app-2k-eval-v1 --output finetuning/data/reviews/app-2k-dependencies.html`。输出禁止覆盖。独立 QA 2 项通过，实际页面 27 项、134 条中文前置关系。MAIN Chromium 离线实测跳转、输入、导出、刷新后导入及错版拒绝，三份页面 SHA-256 一致。

### 2026-12-20 人工依赖复核回放

收到 dependency-review-de7e836d26.json，SHA-256 1093ca7e60559f74ad053f5212e46f90cfc0f7df486c9e93e15af5f8907f3c64。重算页面版本、范围及 27 个有序样本键全部匹配。20 条训练教师和 1 条验证教师均标为正常并行；6 条模型输出中 2 条正常并行、4 条漏依赖。人工意见优先保留。此前第 8 行炒年糕的自动提示未获确认，不补边。

| 验证行 | 菜名 | 前置任务 | 等待任务 |
|---|---|---|---|
| 4 | 豉油鸡 | marinate | start_cook |
| 10 | 香菇牛肉潮汕生滚粥 | boil_millet | boil_mushroom |
| 13 | 韭菜炒鲜贝柱 | wash_beans | fry_beans |
| 14 | 白菜粉丝 | cut_garlic | season_sausage |

MAIN 在本地 finetuning/artifacts/app-2k-eval-v1/review-de7e836d26/ 保存 original-review.json、corrected.jsonl 和 report.json。逐项比较确认只新增上述四条边。四条均可解析并排程，全部 16 条回放解析从 14 到 15、默认厨房排程从 13 到 14。鸡蛋羹虽被判断为正常并行，原有碗的持有和释放仍违反依赖约束；酱炒猪肠粉仍缺默认厨房资源。未自动更改其他字段。没有微调或将验证样本回流。DEV 与 QA 本轮因代理用量上限不可用，MAIN 已直接核验，独立复测待执行。两项模型缺陷仍开放。

### 2026-12-20 独立回放复测

QA 基于 96279a5 在独立副本核对 27 份判断及绑定，复算 16 条预测，解析 14 → 15、默认厨房排程 13 → 14，均与 MAIN 一致。只有验证第 10 行的通过状态发生变化。复测通过仅指修订副本，不关闭原模型的 T09-APP-EDGE-002、T15-APP-DAG-001。

T09-REPEATED-ACTION-003 已修复。开发 088e86a、集成 2b46cb6。t09-1.1 将归一后同名、空名或文字匹配重叠标为 uncertain。test_repeated_actions_and_overlap_require_review 明确覆盖同名、重叠、正序和逆序。独立和集成回归各 71 项通过。真实汤候选任务 64e27313 从 label_invalid 改为 review_required，问题码 dependency_relation_uncertain，training_eligible=false。旧版记录保留。
