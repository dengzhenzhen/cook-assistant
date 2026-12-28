## App DeepSeek 替代检查点

- 2026-12-17 已用 8 条训练、4 条验证、2 条备用的真实 App 对话完成 Qwen3-0.6B 本地 LoRA 试跑。适配器保存重载、推理、App 解析及默认厨房排程已执行。v1 一步 2/4 通过 App 结构校验，均发现语义错误。v1、v2 八步均 0/4 通过 App 校验。不能替代 DeepSeek，未启用生产模型。 详见 finetuning/reports/app-smoke-20261217.json。

- 2026-12-16 GPT-6 Luna 分批初审 78 份 App 回执，MAIN 复核整理后 28 份优先纠正、35 份建议复核、15 份未见明显问题。189 处引文均可在对应原文中逐字找到。按菜谱筛查，未逐字段签署，不计入真人双审、Gold 或训练集。

- T09/T10 纠正入口 d0d3e0b 集成 e5d0538，独立 118 项通过。Chromium 实测展示原值、新值和删除项，拒绝混入同一回执不同修订。3 份本地候选修订补 81 个估计标记，北非蛋另移除备料碗和额外占用。米饭和北非蛋默认厨房可排，蛋挞仍需烤箱。两模型完整掩码预检最长分别为 3295 和 3147 token。未替人工确认，正式签署仍为 0。
- T10-QA-APP-ALIAS-001 经 e6833d5、f727206 修复并集成至 5a8d584。独立和集成 App 回归各 129 项通过，另独立验证 9 个边界。78 份真实表共 799 步，7 份的 57 个任务 ID 标记修正后减少 26 项误报，31 项转为缺备注。余 656 项提示，339 项缺备注、307 项需核实时长来源、10 项缺估计标记。非标准标记不自动展开。 使用 review-packs-v2，原导出保留。

- T10 逐字段签署开发 ec2033c、5c1c2d0，集成 08ad5d2、56bb199。独立 QA 和主分支分别运行 PYTHONPATH=backend:finetuning/src .venv/bin/python -m pytest -q finetuning/tests/test_app*.py，均 116 项通过。另独立验证 73 份未审草稿和 6 种签署篡改均被拒绝。重新核验 1797260388394 原导出，111 项待补、83 项争议。引文及说明草稿仍有 37 项待补（含 10 项自动草稿）、83 项争议。仅纯菜名草稿具备提交签署的条件。实际签署及 Gold 均为 0。

- 78 份回执的原始及规范化答案排程结果一致。两模型均不超长且默认厨房可排的 54 份来自 54 个组（43 条正文、11 条修复）。其余 13 份长度合格的记录中，11 份缺设备、1 份该厨房无解、1 份仅返回菜名。另 11 份超长中 8 份可排。详见本地 review-triage-78.json。此分类仅安排复核顺序，不排除难例。
- 本地 finetuning/data/t08-app-deepseek-initial/review-packs-v1/ 下有 15 个独立包。用 finetuning/app-teacher-review.html 每次打开一个包内 sheets 目录下的全部 JSON，再导入同包 quotes.json。已有个人进度时优先恢复个人导出。每包单独导出保存。已逐字节比对 73 份原表，9,070 项均未判定，1,530 条引文建议保留。

- 2026-12-15 用户反馈第 1 项已处理。工作区最新审核导出仍为 1797260388394，待同步核验，不据此签署。
- 78 条 App 回执以固定版本分词器做完整消息和答案掩码预检，4096 token 内两模型共同容纳 67 条，9 条均超限，烤鱼和水煮肉片仅 0.6B 超限。未截断、未训练。 报告在 finetuning/data/t08-app-deepseek-initial/paired-mask-preflight-78.json。

- 食材引文建议工具 `dff2fec` 经独立 107 项测试及 10 个用量反例验证，修复了按份用量和备选区间被截断的问题。打开审核网页后选择 `worksheets-76/` 的 73 份表，再恢复同级 `ingredient-quotes-73.json`，可核对 1,530 条逐字引文建议。全部判定为空。
- 重新验证 79 份调用链记录，对照排除 1 份，其余 78 份待审回执归为 77 个隔离组。结果保存在 `finetuning/data/t08-app-deepseek-initial/exclusions-v3.json`，尚未分配训练集和评测集。

- 73 份中默认厨房不可排程的 14 份已逐项复核。5 份补烤箱、4 份补蒸锅、3 份补空气炸锅、完美水煮蛋补第二口锅后均可排。田螺酿的 3 个切配步骤各自持续占用刀和菜板至混馅，2 套仍不可排，3 套可排。将 6 处跨步骤占用改为仅在各自切配任务内使用后，纠正草稿通过默认厨房调度。该变更待人工确认。报告 `finetuning/data/t08-app-deepseek-initial/batch-76-kitchen-analysis.json` 和 `snail-resource-proposal.json`，原始回执保持原样。

- 76 条真实 App 文本请求完成，首轮通过 57 条，拒绝 19 条。19 条按生产流程各修复一次，16 条通过，1 条保温时长超限、2 条整体校验错误。首轮与修复分别预留 USD 0.7626206 和 0.1982992，未核账单。单独生成 73 份未签署审核表（9,070 个字段）。详见 `finetuning/data/t08-app-deepseek-initial/` 下的 `batch-76-report.json`、`repair-76-report.json` 和 `worksheets-76/`。报告工具 `8b7f01a` 独立 86 项通过。修复工具 `7835e5f` 及异常输入、终态拒绝恢复修复独立及集成各 90 项通过。
- 批次 73 份菜谱分别调度原始和规范化答案，结果全部一致。默认厨房 59 份可排程、12 份资源不足、2 份在该配置下无解。逐条结果见 `finetuning/data/t08-app-deepseek-initial/batch-76-feasibility.json`。语义质量及人工审批仍待核查。

- 已为教师明示且人工判定允许估计的 10 项生成带“自动草稿”标识的说明，文件 `finetuning/data/t08-app-deepseek-initial/review-audit-1797260388394/evidence-and-notes-draft.json` 可用审核页恢复。草稿审计仍有 27 项待补充、83 项需纠正或核对。原始人工判断及导出文件保持原样。
- 已排除米饭修复及父请求，76 条剩余计划与原计划尾部完全匹配。批次目录 `finetuning/data/t08-app-deepseek-initial/batch-76/`，使用同一账本续跑，硬上限 USD 0.80。

- 批量执行器 `371cb1e` 独立 85 项通过，集成至 `fb92eff`。77 条计划的首条煮锅蒸米饭首次调用因 servings 类型错误被 App 拒绝，离线续跑识别 1 条已完成且无新调用。单独真实修复一次通过结构校验，审核表 `finetuning/data/t08-app-deepseek-initial/batch-pilot-worksheet.json` 含 50 项。后续重新规划需排除该修复及父请求。累计模型请求 8 次，另有搜索 1 次，训练入库 0。

- 人工进度 1797260388394 的独立引文草稿已生成，路径为 `finetuning/data/t08-app-deepseek-initial/review-audit-1797260388394/evidence-draft.json`。74 项原文支持判断附上候选引文，另 1 项空白判断的参考原句见 `evidence-provenance.json`。逐字段核对确认原判断及备注未变。草稿审计剩 37 项待补、83 项需核对，纯菜名记录可进入人工签署。草稿中的引文由工具补充，尚未经审核者确认。

- 已核验最新人工进度 1797260388394，4 份回执及 194 个字段身份均匹配。193 项已判定（100 项原文支持、92 项授权估计、1 项不支持），北非蛋中火热油的名称留空。原文引文和估计说明缺失，且 82 项授权估计未被教师标记。纠正草稿移除备料用碗及关联占用后通过 App 解析和调度，保留原始记录，待复核。审核产物在 `finetuning/data/t08-app-deepseek-initial/review-audit-1797260388394/`。正式签署、Gold 和训练入库均为 0。

- T12-APP-REG-001/002 已在 `af3a87a` 修复，主分支 `aa2a4b8`。用量、时长和连续组间隔校验恢复传入完整原文。独立复测 138 项通过，两个失败用例均在旧版复现。T23 使用实际模型目录及回放路径后 3 项通过。全量复测日志 `finetuning/artifacts/app-regression-aa2a4b8.log`。
- 批次预检 `ee553d2` 独立 83 项通过。104 个签收版本排除 24 个历史版本、3 个已采集家族，剩余 77 个不同请求，预计预留 USD 0.7726206。原单次预算不足以覆盖整批。清单 `finetuning/data/t08-app-deepseek-initial/plan-77.json` 仅作预检，本次未发请求。

- 925a079 全量微调回归 1123 通过、5 跳过、4 失败。T23 模型及回放路径改为仓库实际位置后，定向 3 项通过。两项来源审核失败已由后续修复复测关闭。

- T11 `dd31c7b` 已核对 5 份回执，4 份待审核记录组成 3 组，对照样本已排除。独立 81 项通过。

- 调度检查入口 `collect_app_teacher.py feasibility` 已于 `29f306e` 集成，独立 78 项通过。主仓库重放 4 份回执及 1 份追加烤箱配置，报告位于 `finetuning/data/t08-app-deepseek-initial/feasibility-29f306e/`。使用 `--capacities` 时提供完整的厨房设备数量表，未列出的设备按不可用处理。

- 逐字段进度核对 `6d42088` 集成至 `dc1454d`，独立 64 项通过。运行 `collect_app_teacher.py audit-progress` 时沿用生成审核表的回执、数据库、签收证明和预算账本参数，并用 `--progress` 传入网页导出的进度文件。每条回执分别核对。194 个空白项保持待审，调换字段被拒绝，未知结论送纠正。完整结果最多进入待人工签署，训练及金标准资格均关闭。
- 3 条真实菜谱的原答及规范化答案调度一致，默认厨房 2 条可排，蛋挞补 1 台烤箱后可排。

- 离线对照页 `2f77939` 可直接打开 `finetuning/app-teacher-review.html`，选择 `finetuning/data/t08-app-deepseek-initial/worksheets-duration-v1/` 内四份 JSON。左侧查看原文，右侧逐项记录判断、引文和备注，关闭前导出进度。恢复时先选同一批审核表，再导入进度。已核验四份表的回执、答案和原始回复与旧表一致，共 194 字段、16 条时长提示。页面已做 JS 语法检查，浏览器交互未验证。个人进度须经后续审计和仲裁，当前正式审批为 0。

- App 时长审核提示 `ad47662` 独立 56 项通过，集成至 `cc3ab17`。现有 4 份审核表生成 16 条待核提示（玉米饭 2、北非蛋 10、蛋挞 4、菜名 0），详见 `finetuning/data/t08-app-deepseek-initial/duration-review.json`。提示需回看原文，尚无人工结论。

- 第二轮组件集成至 `3bfb4d0`，独立 56 项通过。真实签收材料对照调用通过 App 解析并重放为仅供对照。累计模型调用 6 次，搜索 1 次。上次回归会话丢失，已对 `925a079` 重新执行微调全量测试，日志位于 `finetuning/artifacts/app-regression-925a079.log`。

- T08 离线采集修复 `00cc951` 已独立复测 23 项通过。T08-APP-QA-001～003 关闭；004 的粘贴文本规范化和显式菜名首轮均已复测关闭。
- T08 两项采集准入缺陷 005、006 由 `0069deb` 修复，独立 34 项通过，集成至 `83200d1`。104 个签收来源版本通过授权预检。
- 真实 DeepSeek 文本首轮累计 3 次，2 条结构通过待语义审核，1 条 `max_holding_seconds` 类型校验拒绝，入库 0。007 修复集成 `081bf8f`，独立 42 项通过，首条原始回执保持原样并已离线重放。证据目录 `finetuning/data/t08-app-deepseek-initial/`。显式菜名首轮已集成 `781ceb2`，独立 53 项通过，真实请求 1 次命中正确分支。App 修复重试集成 `f5eeaf9`，独立 57 项通过，真实一次修复通过。累计 3 条菜谱及 1 条菜名路由待审。008 跨账本并发预留修复集成 `77f297e`，独立 64 项通过，已关闭。搜索后续离线准备 `4f2a1b9` 已集成，独立 59 项通过。真实在线搜索和审核表集成 `c4684ea`，独立 86 项通过。009 已修复关闭。实际搜索一次获 5 条，均未匹配签收来源，未发第二轮模型请求。4 份审核表共 194 项待核，训练审批仍未执行。
- T12 同请求对比和 T15 协议约束已提交 `67b208e`。已有训练工具定向回归 17 通过、3 跳过。4 条真实待审回执使用固定 Qwen3-0.6B tokenizer 通过 4,096 token 掩码预检；App 新协议打包、基线和训练未运行。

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

2026-12-20 Decision-026。T08 采集会话 42876，检查 app-2k-v1/bulk.log 和两本 live 账本后再决定是否续采。T11 DEV 77c171b 待独立真实回执复测。T15 39eb8ef 等待 2000+16 条。T10 真人 Gold 仍为 0。

2026-12-20 c6bfc41。2,227 个请求已结束，不再补采。2,034 条合格，pack-v1 为 2,000+16。真实训练会话 7174。首次微调全量回归 1,221 通过、5 跳过，T23 缺少临时重放及模型路径导致 2 失败。独立 QA 在 comparison/.venv 生成 CPU 重放后复测会话 24877。

2026-12-20 e4c241a 工程试验完成。GPU 31775 和评测 22993 均退出 0，不需重启。250 步，验证损失 0.969391 → 0.329337，App 解析 4/16 → 14/16。T15-APP-DAG-001 待后续独立样本验证。正式 T10 Gold 仍为 0。详见 finetuning/reports/app-2k-v1.md。

2026-12-20 T19 0ccffcf 和 T09 47c653a 已核验，15 项测试通过。2,227 笔教师调用按用量约 8.52 元，余额 0.10 元，不再付费。待复核任务链见 finetuning/artifacts/app-2k-eval-v1/dependency-review.json。T09-APP-EDGE-002 和 T15-APP-DAG-001 未关闭，正式 Gold 缺失，继续隔离工程验证集。

2026-12-20 T09 5b963d4 页面独立 QA 和 Chromium 验证通过。finetuning/data/reviews/app-2k-dependencies.html 共 27 项，留空待复核，原始标签未修改。

2026-12-20 341f94b，T05 缓存隔离报告已生成 app-2k-v1/quarantine-coverage.json，184 个菜名仍有候选，正式覆盖新增 0。25 项定向测试通过。正式 T10 独立真人签署和双审未就绪，禁止把工程试验当作正式消融或 T17 候选。无采集和训练任务运行。

2026-12-20 T09 de7e836d26 已导入 27/27，正常并行 23，漏依赖 4。仅修正预测副本，MAIN 回放 15/16 解析、14/16 排程。独立 QA 受用量上限阻塞；后续验证 review-de7e836d26/，继续检查鸡蛋羹资源占用。T10 SQLite 三库 7 条候选待核验并按版本去重，DEV/QA 委派未完成。

2026-12-20 96279a5 复核副本独立验证完成。d92989e 和 2b46cb6 已集成。T10 候选 finetuning/data/reviews/t10-candidates-v11.json 只有 5 个版本，6 个任务，7 条记录，不计作正式 Gold。T09/T10 独立与主分支各 71 项通过，等待新增来源及正式审核。

2026-12-20 fcb5351，T10 真实待审材料 finetuning/data/reviews/t10-evidence-v11.csv，156 行，QA 8 项、集成 79 项通过。仅 4 个菜名、5 个版本，不满足 300–500 条正式目标，待人工审核、新来源和分层标签。

2026-12-20 T10 f9a894b。已验证审核表读回与双审身份、仲裁时间。独立与主分支定向各 95 通过。finetuning/data/reviews/t10-evidence-v11-audit-initial.json 为首次空表核对。等待真实审核、新来源与分层证据，未签署，未生成 Gold。未发起付费请求。

2026-12-21 e07c418 工作区回归。后端 154 通过，微调 1292 通过、5 跳过，指定 Qwen3.5 本地路径和 comparison 依赖后单独补测 5 通过。T06 签收入口在库副本复验 104 条。T10 正式 Gold 未冻结。

2026-12-21 T15 99d3ae5 独立 QA 与集成 102f683 各 6 项通过，2016 条事后重放、250 步计数一致。T09 鸡蛋羹资源释放有复核冲突，原始预测与签收保留。下一步仍待 T10 正式审核和来源扩充。

2026-12-21 T10 隔离检查 13b45c3 → ec33a45，独立及集成各 3 项通过。HowToCook 248 条来源待核，App 18 条未选记录独立隔离。均不算正式 Gold，不能合并推算覆盖。

2026-12-21 T23 3f5a7bb → 0fa334f，双模型 2016 条长度及掩码通过，独立 8 项、联合 17 项通过。正式质量对照待 T10/T12。

2026-12-21 T23 工程推理版本 425db5f，首批 4 条已保存，评分器 08d85d4 的 T23-QA-PREFIX-001 已分配修复。恢复时先检查运行进程和批次，再决定是否 --resume。

2026-12-21 8a63bd8。T23 工程推理已完成 16/16，QA 与主仓报告一致，T23-QA-PREFIX-001 关闭。0.8B 基座 0 条可解析，未做上线或选型。正式对照待 T10/T12。

2026-12-21 T10 本地字段复核页面 bc4fff7，6 组 156 项已验证导出与读回，未提交审核。T23 稳定性审计工具 195dc4c 通过单测。

2026-12-21 T23 两轮 48 对工程预测文本完全一致。严格 JSON 对象可比较且一致的有 36 对，另 10 对含重复键、2 对截断。T20-QA-DUPKEY-001 已关闭，a4aebc9 后端 169 项通过。正式基线与部署门槛仍待验收。

2026-12-23 T09/T10 AI 工程复核。156 项读回，鸡蛋羹补边副本解析 16/16、排程 15/16。原始模型与人工签收未变，Gold 仍为 0。

2026-12-23 T12-QA-DUPKEY-001 集成 09968e1，独立 31 项、联合 230 项通过。正式质量对照待金标准。

2026-12-23 T23 工程训练已从第 10 步恢复至按 250 步结束的策略 1cc4b98，保留显存保护与累计时间。状态见 finetuning/artifacts/app-2k-train35-v1/metrics.json 和 budget.json，恢复前先检查运行进程。T10-QA-DUPKEY-002 已关闭，微调回归 f085415 启动时 1360 通过、5 跳过，固定比较环境补测 5 通过。

2026-12-23 T23 最终评测工具 ffac7e0 已集成，真实训练已越过第 10 步恢复点。最终模型未生成。

2026-12-23 T23 工程双 LoRA 对照完成，51c3e78 验证 0.8B 已完成 250 步，16 条中 0.6B 与 0.8B 分别解析 14、12 条，可排程 13、10 条。详见 finetuning/reports/app-2k-lora-pair-v1.json。正式选型仍待验收。

2026-12-23 4d6d835。T16 记录工程联合检查与缺口，T17 完成本地 0.6B 合并重载，311 个张量一致，16 条中 3 条文本变化、0 条评分变化。正式 GGUF 转换未批准。

2026-12-23 T09-APP-EDGE-002 在 0.8B LoRA 同样复现。两条解析成功的样本存在漏依赖，8 次排程对照见 app-2k-q35-order.json。T16 不冻结。

2026-12-23 T09 9bc91aa 增加漏依赖复核，独立 31 项、主仓联合 150 项通过。已知验证样本触发 3 条提示，T09-APP-EDGE-002 部分缓解，仍开放。

2026-12-23 T09 t09-1.3 焯水依赖复核 28f3af8。32 条存量预测经检查后 18 条完成本地排程 API 回放，5 条转复核，6 条解析失败，3 条冲突。仍有整步漏提取风险。

2026-12-23 T09 集成 f7b8c3f、f121ee9、e4c159e、d7c0079。第 14 条漏炒肉丝转复核。32 条回放中 17 条排程、6 条复核、6 条解析失败、3 条冲突。f169446 独立复测 5 项通过，后端全量 174 项通过，训练环境仅收集 1385 项。关闭 005、006，004 仍需改善模型。

2026-12-23 T08/T12/T15 工程扩充至 6438d17。DeepSeek 1277 份新回执全部 HTTP 200，919 份初检通过，按原可选字段规则复核后 1139 份合格，1136 份加入训练，3 份不足整批留存。项目估价 6.198464 元，同期账户余额下降 4.15 元，余额差不能代替逐笔账单。详见 finetuning/reports/app-expanded-collection-v1.json。旧 2000 条前缀及 16 条验证均字节一致。基线 95/115，整菜 9/16。0.6B 扩充训练已启动，目标 3136 条、392 步，正式验收未完成。

2026-12-23 6438d17 工程重训完成 392/392 步，耗时 4217 秒，峰值 4.02 GB，验证损失 0.969391 → 0.313397。适配器位于 finetuning/artifacts/app-expanded-v1/adapter。独立 QA 20bba55 核验权重及数据绑定，复测完整率和排程报告字节一致。微调全量 1390 项通过，另 5 项在指定模型环境补测通过。动作 75/115，整菜 9/16，解析 12/16，低于原版动作覆盖和解析表现。T15-APP-REPEAT-007 开放，不升级候选，详见 finetuning/reports/app-expanded-results-v1.json。

2026-12-23 T23 f1f9b86、a575c58，0.8B 已启动与 0.6B 同包重训，3152 条掩码检查通过，完成后核对 392 步适配器和 16 条配对结果。

2026-12-24 T23 扩充包 0.8B 完成 392 步，累计约 33607 秒，显存峰值 5.78 GB。独立 642f222 验证 372 个张量，完整率与排程复算一致。相同 3136+16 数据上，0.6B → 0.8B 解析 12 → 16，动作 75 → 109（共 115），整菜 9 → 10，默认排程 10 → 13。详见 finetuning/reports/app-expanded-q35-pair-v1.json。仅工程对照，未完成目标 CPU 验收。

2026-12-24 T23 已在 comparison 启用 FLA 和 causal-conv1d。独立 10 步 GPU 训练和 372 个张量复验通过，原 392 步适配器保持不变。详见 finetuning/reports/app-q35-fast-smoke-v1.json。

2026-12-24 0.8B 工程实验 c9a4589、41c496a、823ac4b、64ace22、d75da18。独立副本 d244940 定向 13 项通过，另有合成报告和新增案例测试。48 条合并前后 44 条文本相同，均解析 47 条，动作 298/322。已导出 F16、Q8_0、Q5_K_M、Q4_K_M，双线程 CPU 实测中。可复现命令见 finetuning/evaluation/app-independent-v1/README.md，非正式 Gold。

2026-12-24 T17/T18/T23 工程对照完成。d75da18 四档 192 次完整生成及 96 次限长并发探针，QA 656dbcc 独立重算主报告一致。首轮根环境缺 Torch，25 通过、3 失败，切分到微调与后端各自环境后 22+6 项通过。全组 F16/Q8/Q5/Q4 动作覆盖 91.61%、85.40%、72.36%、85.71%。Q4 独立31为 96.52%，旧16仅 66.09%，T23-APP-Q4-009 开放。详细结果 finetuning/reports/app-gguf-48-v1.md。未签收正式 Gold、目标机容量或上线。
