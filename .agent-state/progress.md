## T05/T08 集成检查点

- `6945f60` 的相关主分支回归 300 项通过，覆盖采集、存储、清洗、范围证据、教师接入、Gold 回执和对账工具。古籍隔离导入三项缺陷均已关闭，独立 QA `ac8457c`。
- T08 配对运行器 `08f016c` 尚未合入，DEV 正在修复两项签收和回执完整性缺陷。100 个计划来源与教师实际选择一致，正式实验未开始。

## T08 Ollama 正式接入检查点

- T06 签收阈值 0.863309 已通过 T08 验证。T08 试跑回执和 T07 用时区间修复见 `6743143`；基线 T07/T08/T10 定向 104 项通过。
- DEV 工作区 `/tmp/recipe-t08-line-ollama` 基于 `6743143`，负责 Ollama 原生入口、行号引文转换及原始回复审计。QA 准备提交 `02baed5`，等待固定开发提交。正式候选与付费配对未运行。
- 签收样本池 104 篇、80 家族、1 发布者，覆盖核查 `78961f5`。

# 当前可靠检查点（2026-12-01）

- T05 最新固定快照 `10daf7b` 后端 154 项与采集/清洗/校准定向 143 项通过，JUnit 为 `finetuning/artifacts/t05-live-{backend,targeted}.xml`。锁定依赖恢复会话 `57895` 已退出 0。普通微调回归 892 项通过、5 项跳过及 1 项排除；锁定 Transformers 5.3 重放 0.8B 工程冒烟后逐项补测 6 项均通过。报告和回执位于 `finetuning/artifacts/t05-live-{integration-phase1.xml,regression-locked.xml,native-replay.json}`。

- T06 历史校准准备与汇总已集成，固定快照 `6d231f8` 全量回归 JUnit 已生成，后端 154 项通过，微调 885 项通过、5 项跳过；5 项与锁定环境独立补测逐项匹配且均通过。报告位于 `finetuning/artifacts/t06-history-{backend,integration,regression-locked}.xml`。真实历史仍待新的审核记录。

- T06 纯文字兼容集成快照 `ab5bdcd`，后端回归 154 项通过、锁定 Transformers 5.3 补测 5 项通过。全量微调会话 `1420` 已退出 0，869 项通过、5 项跳过，跳过项与锁定环境补测 5 项逐一匹配；产物 `finetuning/artifacts/t06-ttdares-{backend,integration,regression-locked}.xml`。

- 固定快照 `3a6b1de` 的 T06 Wikibooks 集成回归：后端 154 项通过，JUnit `finetuning/artifacts/t06-wikibooks-backend.xml`。实际 0.8B 冒烟回执 `/tmp/cook-t06-t23-native-replay.json`，锁定 Transformers 5.3 定向 3 项通过。微调全量会话 `38776` 已退出 0，852 项通过、5 项跳过。跳过的 5 项使用固定 0.8B 文件和 Transformers 5.3 重跑，全部通过；JUnit `finetuning/artifacts/t06-wikibooks-integration.xml` 和 `finetuning/artifacts/t06-wikibooks-regression-locked.xml`。

- T23 固定 0.8B 分片（1,746,942,600 字节）SHA-256 校验通过，下载会话 `54330` 成功退出。原比较锁定环境同步 `45038` 与原生 CPU 冒烟 `95557` 均已成功；工程回归 3 项通过。
- T21 模拟工具已在 `fc15a6a` 集成，真实流量尚未运行。T22 前置未满足，未启动扩量。
- T23 当前尝试恢复固定 0.8B 环境。授权环境固定 config 已可下载，模型文件写入 ignored `finetuning/models/qwen3.5-0.8b`；权重已从 222,048,256 字节断点续传，下载句柄 `54330`、独立依赖安装句柄 `45038` 已确认在运行。首次检查点尚无完整权重校验或工程重放结果。
- T23 阶段 2 DEV 固定提交 `646fc8c`（独立 QA `d41e1f3`，24 项定向通过）与 `c3f5d1b`（同源 Gold、T15 数据门槛和预算验证的 0.8B 训练入口，已转独立 QA）。预算修复 `190858e` 经独立 QA `7a89d8f` 验证，阶段 2 工具已集成。原始模型 GGUF/BF16 和 Q4_K_M 本机生成检查已记录于 `7d8558c` 与 `b95bda6`；真实 Gold、训练、目标 CPU 和最终选型尚未执行。

- T23 集成检查点 `7ebacc6` 完整回归已退出：微调 `6034` 758 项、后端干净快照受审重跑 `6768` 154 项，均 exit 0、零失败/错误/跳过。JUnit 为 `finetuning/artifacts/t23-recovery/stage2-full.xml` 和 `stage2-backend.xml`。原后端沙箱会话 `21701` 因 TestClient 停滞而中止。

- T23 四组矩阵工程实现已交 DEV，独立工作区 `/tmp/recipe-distillation-t23-matrix-dev` 基于 `b9ed5e6`；QA 同时准备验收矩阵，待固定 SHA。保留 T16 严格 0.6B 入口，双模型须核对同源病例、规则以及实际发送的 RAG 原文。正式 Gold/训练包未发现，本机锁定 Torch 检测 CUDA 不可用。

- T23 四组矩阵执行 `c5f0cac`、跨模型比较 `964ea90` 与 tokenizer 修复 `5aad223` 已固定，独立复测证据 `e541631`。预算与训练证据修复 `fd52ce1`/`90a7262` 独立 QA `c5bc794` 验证，已集成；MAIN 定向 40 项通过，另在锁定环境复跑 10 项全部通过，真实 Gold、训练及四组评测仍未执行。

- T23 四组矩阵集成 `c296e15` 的干净 Git 快照 `/tmp/cook-t23-matrix-main-vspqWH`：后端受审回归 154 项通过、exit 0，JUnit `finetuning/artifacts/t23-recovery/matrix-backend.xml`；微调首次会话 `87785` 785 通过、1 跳过、1 失败（Git archive 缺历史；供历史后定向复测通过）；含历史全量重跑 `59650` 已完成，786 项通过、1 项跳过（实际 tokenizer 用例已在锁定环境单跑通过）、exit 0。报告 `finetuning/artifacts/t23-recovery/matrix-full-with-history.xml`。DEV 已接续 0.8B 正式导出工程，QA 并行准备。

- T23 导出工具集成 `db6a87a`，两项 P1 独立关闭 `49cdb20`，合入定向 36 项通过。干净快照 `/tmp/cook-t23-export-main-RBMMN0` 后端 154 项通过、exit 0，报告 `finetuning/artifacts/t23-recovery/export-backend.xml`；微调全量会话 `68311` exit 0，800 项通过、1 项跳过（该 tokenizer 用例已在锁定环境单跑通过），报告 `finetuning/artifacts/t23-recovery/export-full.xml`。正式导出与 CPU 测量未运行。

- T23 目标 CPU 工具已集成 `acb6cdb`，独立及集成定向各 49 项通过。干净快照 `/tmp/cook-t23-cpu-main-17EBWg` 后端 154 项通过、exit 0；报告 `finetuning/artifacts/t23-recovery/cpu-backend.xml`。微调全量会话 `11588` exit 0，811 项通过、1 项跳过（锁定环境已单跑该用例），报告 `finetuning/artifacts/t23-recovery/cpu-full.xml`。双模型 CPU/成本消费器开发与独立验收准备已分派；正式测量未运行。

- T23 双模型容量/成本工具集成 `5bc10ec`，独立 QA `d709500` 定向 23 项、MAIN 66 项通过。干净快照 `/tmp/cook-t23-capacity-main-qPPz7y` 后端会话 `36186` 154 项通过、exit 0，JUnit `finetuning/artifacts/t23-recovery/capacity-backend.xml`；微调全量 `47288` exit 0、823 项通过、1 项跳过（锁定环境已单跑 tokenizer），报告 `finetuning/artifacts/t23-recovery/capacity-full.xml`。T06 审核表仍为 0/100，未发现冻结 Gold 或训练包。

- T06 校准工具已集成 `a1aec2c`。干净快照的 JUnit 收据 `finetuning/artifacts/t23-recovery/t06-final-{backend,full}.xml` 分别显示后端 154 项通过、微调 831 项通过和 1 项跳过，均无失败或错误；跳过的 Transformers 5.3 用例已有锁定环境实跑证据。真人审核仍 0/100。另生成本地 `finetuning/data/reviews/t06-howtocook-0ef484a-difference-guide.csv`，已核与审核表的 100 个编号一一对应。

- T05 Wikibooks 试导入 `78e6b2e` 已独立复核，两道菜各有两篇不同发布者候选，复跑新增 0 条，付费调用 0 次。全量多来源与真实 API 门槛待完成。

- T05 第二批试导入 `7e6f251` 经独立 QA 重放 5 条、重跑 0 条，两批合计 7 道菜具备两个不同发布者的候选，真实 DeepSeek 和全量覆盖待完成。

## 历史检查点

# 当前可靠检查点（2026-11-30）

- 主计划 23 项，正式验收 5 项。T20 后端本地识别工具集成于 `158b24b`，后端 118 项、微调 733 项通过；正式候选未启用。
- T21 在独立 `/tmp/recipe-distillation-t21-dev` 开发，基线 `087dde2`；控制器 `18d1baf` 已完成首验，监控隐私修复 `9162507` 经独立 QA `da67be6` 复测 7 项通过。服务接线等待固定提交。独立 QA 矩阵 `60f3f80` 已纳入 `663b7d5`。
- T21 主分支 `9451373` 记录模拟 provider 回滚。临时 SQLite 中已保存菜谱保持一致，切换后旧导入缓存未复用；真实流量 0。
- 下一步：T21 流量接入、观测与自动回滚的固定提交交独立 QA。真实流量仍依赖 T19/T20 和冻结服务指标。

## 历史检查点

# 当前可靠检查点（2026-11-30）

- 主计划 23 项，正式验收 5 项（T01/T02/T03/T04/T07）。
- T18 CPU 压测工具集成于 `b55869c`，独立定向 38 项通过。目标机、合格模型和冻结预算仍待准备。
- T19 成本与预算工具集成于 `946ee9b`，独立复测 89 项和主分支微调回归 733 项通过。真实账单、人工和训练部署成本未验收。
- T20 独立验收矩阵已集成于 `57c4ea9`。DEV 在 `/tmp/recipe-distillation-t20-dev` 开发本地 provider 与后端接入，首个固定提交待 QA。
- T06 人工去重仍为 0/100；工作表导入脚本及独立测试分别集成于 `8ce33df` 和 `186abd6`。
- 下一步：收到固定 T20 版本后安排独立 QA。正式模型启用保留 T16/T18 门槛。

## 历史检查点

# 当前可靠检查点（2026-11-29）

- 主计划 23 项，完整验收 5 项（T01/T02/T03/T04/T07）。
- T17 工具于主分支 `f85f60c` 集成，四项 P1 已关闭。独立 QA 定向 22 项通过；集成微调回归 663 项通过。真实候选仍待 T15 训练、T16 冻结选择及人工 Gold。
- T18 正在 `/tmp/recipe-distillation-t18-dev` 的 `distill/t18-dev` 开发。DEV 流式测量 `7fff097` 和修复 `a652052` 已提交，独立 QA `d79ef96` 定向 14 项通过并关闭前三项缺陷。整体截止仍待执行器；QA 验收矩阵 `1daed24` 已集成到主分支 `acc65dc`。
- T18 本机两请求 SSE 探针 `8231608` 验证了重叠、客户端首响应计时及结束帧吞吐字段。本地原始证据在 `finetuning/artifacts/t18-sse-probe/events.json`。正式 T18 等待合格候选、目标 CPU 和冻结预算。
- 下一步：收到执行器固定 DEV 提交后复测截止时间和压测证据链；保留用户工作区已有更改。

## 历史检查点

# 当前可靠检查点（2026-11-21）

- T23集成回归9fb053e结束：后端受审环境102通过/exit0；微调577通过、2失败。两处为T12 QA测试未适配runner_factory与rules_provenance，独立QA修复中。
- T15小样本训练入口已提交8de01d1，实际训练未运行。独立QA发现冒烟产物校验缺口007，DEV修复中，T16已有未提交矩阵框架。

- MAIN9fb053e已集成T23六个业务提交和三份独立QA用例，业务与DEV fb3e6be相应文件字节一致；正在跑全量回归（backend77857/FT7552，耐久退出收据见tasks.json），Ruff通过。T15预检已集成；完整执行器仍待005补齐验收。用户原有修改保留。
- 本次后端102 passed且进程exit0；FT完整JUnit552 tests/0失败/0错误/0跳过、633.643秒，未残留进程，但额度中断后终端句柄丢失，FT进程退出码NOT_RECOVERED。合计654个断言通过，不宣称退出码全验证；最近完整退出码全回归仍db63ab4的641 passed。Ruff通过。
- QA7bff4d6固定c3fef94+2649544关闭T15-RUNNER-QA-001..004（工具局部）：快速18pass1xfail，固定tokenizer自编2k联测7pass/358.50s/exit0。005 tiny-smoke待补；006已由02781a4修复并经QA ad881a5独立22pass关闭（Toy范围），执行器仍未集成。预检旧Bug001..003已关闭，RUNNER编号避免冲突。
- QA bb05388已关闭T23指纹/截断及实际native输入接线缺口；DEV fb3e6be已修原生超时，含两模型固定CPU连续短生成、强制超时及恢复工程证据。QA b78009c已独立验证两模型各四阶段工程smoke及timeout/pipe/回收，18pass、实际短生成exit0；代码已集成，目标Gold基线仍0。T23独立0.8B环境与固定原生文本2token CPU工程smoke已由9c12419通过，不是Gold基线、质量结论或CPU发布压测。0.6B环境锁保留。
- 任务共23项，完整已验收5项T01/T02/T03/T04/T07；T05/T06/T08/T09/T10/T11/T12/T13/T14仅工具组件通过；T15部分通过、执行器修复中；T16..T22待开发（T22条件扩展）；T23阶段1进行中。
- 真实351公开来源含原60；clean351/簇351/隔离0/100pendingpairs/快照702层。单仓库、人审0、.88阈值未校准、training_eligible:false。真实Gold、双审、LIVE教师、有效2k train、两模型Gold基线、真实SFT及发布均0或NOT_RUN。
- T01预算/性能/质量目标未冻结；禁止目标模型optimizer训练。Toy/injected engine和结构2k测试仅验证工具。真实条件不足不阻止编写执行器；不将工具通过等同于任务完成。
- 多次额度中断均核实际Git/进程/产物后恢复，未丢WIP。后续长测试应保留耐久日志及退出码收据，避免只依赖终端句柄。commit message必须简述具体修改内容。

## 历史检查点（当前状态以上为准）

# 当前可靠检查点

- 主计划23任务。T01/T02/T03/T04/T07共5项已验收；T05工具/IMPORT与T06离线工具局部QA通过，整任务外部条件仍BLOCKED。主分支0ef484a。
- 最近集成全回归361 passed、Ruff通过；用户已有未提交后端/.gitignore/.vscode等改动保留。
- Root实际导入60/重跑0、DeepSeek调用0；clean60/簇60/隔离0、100对待人审且人审0、阈值0.88未校准，training_eligible:false；root快照120层记录验证通过。
- 原文：finetuning/data/public-candidates/howtocook-58c1b9af7900a9489c340bca39ef94a9a62314b1.jsonl（ignored）。Root数据库finetuning/data/main-integration-0ef484a.sqlite；清洗产物finetuning/data/main-clean/howtocook-0ef484a-v1；快照finetuning/data/main-snapshots/howtocook-0ef484a-v1。
- DEV /tmp/recipe-distillation-dev distill/dev，/root/dev_teacher：恢复已有未提交T08 teacher.py/configs/prompts/tests与collection预算扩展；不得丢弃。
- QA /tmp/recipe-distillation-qa distill/qa，/root/qa_teacher：先核已提交T05预算数值边界，再按指定T08 commit独立验收。
- 已有已报告Bug全部关闭；不把真实DeepSeek未执行、多来源不足、真人审核和教师100配对缺失伪造为通过。
- T08实际批量标注受T06人审校准和0调用预算保护，仅离线Mock候选工具开发；随后T09工具按依赖推进，不能启动真实训练/发布。

## 历史阶段记录（当前状态以上为准）

# 当前可靠检查点

- 主计划23任务；T01/T02/T03/T04/T07共5项已独立QA验收并集成，主分支b4de871。
- T02 QA0f3c6c3完成真实GPU/adapter/F16转换/CPU兼容性，T07 QA5965c3e完成77项定向契约回归；全部已报告Bug关闭。
- 集成全量回归325 passed（含既有用户后端未提交修改）；Ruff通过。
- DEV /tmp/recipe-distillation-dev distill/dev，/root/dev_cont：T05采集工具与公开原文IMPORT开发。
- QA /tmp/recipe-distillation-qa distill/qa，/root/qa_cont：等待T05已提交版本。
- 已取得60篇真实公开HowToCook原文，固定commit58c1b9af7900a9489c340bca39ef94a9a62314b1，Unlicense声明与Git blob逐字节核对。持久ignored原文在finetuning/data/public-candidates/，尚无人审/教师标注，training_eligible:false。
- 未调用真实付费DeepSeek API，不能将IMPORT或Mock冒充该真实集成；当前单一仓库也不是每菜2～3独立域来源。
- 当前：T05开发提交aa5cf95，QA发现两项费用Bug，修复df5c58f复测中；T06离线清洗开发并行。人工审核、金标准及目标生产预算仍缺，后续验收不得伪造。
- 用户原有未提交修改保留；DEV gradlew.bat既有修改不纳入提交。

## 历史阶段记录（当前状态以上为准）

# 当前可靠检查点（恢复核验）

- 主计划：docs/RECIPE_DISTILLATION_PLAN.md，共23项任务；T22是条件扩展。
- 集成分支main已接受T01/T03/T04（T04业务集成cfae83c）；T02 MAIN真实GPU/adapter/GGUF/CPU已通过，正式可复现提交/独立QA待完成；T07待修004。
- DEV：/tmp/recipe-distillation-dev，distill/dev，HEAD e234a5c；恢复Agent /root/dev_resume，完成T04未提交种子目录。
- QA：/tmp/recipe-distillation-qa，distill/qa，HEAD a24146c（DEV e234a5c的精确取版）；恢复Agent /root/qa_resume，独立验收T07。
- 所有已报告Bug关闭；Ruff修复10fabec经QA e9c4165通过并已集成。
- 上次额度导致自动审批未执行状态提交、QA中断。此次重新检查了Git/worktree，没有按意图推断完成。
- 安装旧句柄8870缺失、无相关活进程；现有独立env5.3G，核心训练包已安装，ortools/ruff未安装。继续基于锁补全而非从零重装。
- 用户原有修改仍保留，DEV的gradlew.bat现有修改不得纳入项目提交。
- 下一步：T04开发与T07QA并行；随后T02真实兼容性冒烟。未建立真实人工金标准，未授权真实付费调用，目标CPU预算尚未冻结。

## 历史阶段记录（只作追溯，当前状态以上为准）

# 菜谱蒸馏持续工作检查点

- 主计划：docs/RECIPE_DISTILLATION_PLAN.md（23任务，T22为条件扩展）。
- 当前：T01已验收，DEV 3a8fbfe，QA ae9c2d8，72项测试通过；两个Bug已关闭。DEV继续T02。
- MAIN 当前 main，DEV /tmp/recipe-distillation-dev，QA /tmp/recipe-distillation-qa。
- 已有用户修改保留：.gitignore、.vscode/launch.json、.vscode/settings.json、backend/service/__main__.py；未跟踪 starttunnel.sh、字体 .uuid。
- 分支创建首次受 .git 写权限限制，已通过受审权限升级成功创建两个独立worktree。
- 默认沙箱GPU访问受限；受审升级查询已确认RTX2080Ti 22528MiB可用，尚未验证训练框架；不使用付费API，不生成伪审核/训练/性能结果。
- 下一步：QA返回T01验收；DEV完成T02后继续T03/T07。

- T02部分交付85c5f07：uv.lock离线校验、JSON/编译检查通过；真实模型/adapter/GGUF CPU为NOT_RUN，QA检查工具；DEV已继续独立T03。安装进程由DEV持有session8870。

- T03开发完成52e2536，23项开发测试通过，QA独立验收中；DEV先修T02-QA-001再T07。

- T02工具/锁QA局部通过3427d64，79项通过，依赖Bug关闭；真实冒烟NOT_RUN。T03 QA失败4ec953f，3Bug待修，未集成。DEV先修基础Bug再继续T07。

- T03 cb49b56复测中：原001-003已关闭；004通用token键与005严格计数修复待QA。DEV继续T07。

- 当前可靠检查点：T01/T03已验收；T02工具局部通过，真实冒烟未完成；DEV开发T07；全部已报告Bug关闭。T03 QA71692fa，主分支6ea6369。

- T07开发完成e234a5c，43项开发测试+Ruff通过，QA排队；DEV转T04。独立lint修复10fabec待QA复核。

- 恢复后进展：T04 cf91181经QA7bb2dff验收并集成cfae83c（532种子）；T07 001-003已关闭但004冒号误拒待修，未集成；T02 MAIN已真跑通GPU/adapter/GGUF/CPU-server，正式提交和独立QA待完成，临时server已停止。
