# T23 双模型 CPU 与成本比较：独立 QA 准备

依据已提交 MAIN `acb6cdb`、T23 §4、T18、T19 `cost-ledger.md`、当前 `t18_benchmark.py`/`t23_cpu.py`/`cost_ledger.py`。只读已提交版本；未检查 DEV 草稿，未运行模型、压测或付费调用。当前两模型真实 Gold/训练/正式目标 CPU 和发票均缺，**比较结论 NOT_RUN / BLOCKED**。

## 固定比较工具到达后的验收矩阵

| 边界 | 真实证据和计算 | 最小负例 |
| --- | --- | --- |
| 双候选资格 | 分别用原 T18 `verify_target_report()` 核严格 0.6B，T23 `verify_report()` 核 0.8B；两份真实量化产物、完整分阶段质量批准、T01 预冻结预算/目标机与 raw/warmup 重放均通过。比较器只消费重算结果，不信两份 manifest 自报 `REVIEW_REQUIRED_TARGET_MEASURED`。严格 0.6B 达标结论单列。 | 一边是工程 scope/Toy、未训练 LoRA smoke、缺人工来源审核/阶段报告、旧版本/错模型或失败预算，整个正式比较停在 `BLOCKED`；不能借另一边达标补齐。 |
| 同机器与负载 | 硬件 CPU 型号/物理核/ISA/OS/RAM/亲和/cgroup 与同一 T01 目标身份逐项相同；同 llama.cpp server revision、线程、上下文、并发 1/2/4、timeout/输出上限、Gold/request/workload 原文、case ID、病例顺序和每桶边界。两模型 tokenizer 的实际输入/输出 token 数及单边超长另列；只在共同覆盖样本比较模型差值。 | 改主机、一个 profile、workload SHA、病例身份/原文/顺序或删除单边超长/失败后仍报公平差值必须拒绝或明确不可比。不能仅凭同 `n_predict` 认定同文字覆盖。 |
| 固定分母与不确定性 | 每主要长度桶 × 冷/热 × 并发配置 ≥30 attempts；按计划 cell 检 case/phase/concurrency/warmup，实际波次证明在途重叠。延迟、TTFT、吞吐、RSS、模型及服务文件大小、timeout/失败都带各自 N、缺失数与波次 bootstrap CI；对同一病例/配置逐对计算差值，超时留原分母并按预登记处理删失值。 | 顺序请求冒充 C4、把失败从 N 删掉、空桶 P95=0、用冷/热混合分布求平均、把 4 条同冷波当 4 次独立启动、用请求的输出上限当实际输出长度，均拒绝。不能从两个不配对的均值直接宣称逐病例胜负。 |
| 质量与资源权衡 | 两模型各相对自身高精度基线计算量化退化，再对同源 Gold 的 Schema、实体/数字、关键依赖、自动通过/回退和真实来源支持切片作配对；列 0.8B 额外质量收益发生的病例。质量、延迟、内存必须各自满足预登记硬门槛，再讨论取舍。 | 只横比两个量化总分、用质量收益抵消超过内存/延迟硬限、把 0.8B 称作满足严格 0.6B 合同、缺质量 Gold 时凭 CPU 工程结果选型均拒绝。 |
| 训练成本 | 对两模型 direct/layered 四份 T15/T23 FULL_PILOT、共享审批与热账本按模型/路线对账 wall/GPU 时间、训练行数、有效已审样本、重试/恢复及实际费用。T19 `reconcile_training()` 的 `estimated_rental_usd` 是配置小时价估算；`invoice_declared_usd` 只在外部发票绑定后作为申报现金，能耗/折旧仍未知。每有效样本分母须有真实审核和去重结果。 | 缺发票、缺训练或只有 Toy/tiny smoke 时不能填实付现金或每有效样本费用；同一试验重算两次、只加两模型各最好一次/不同调参预算混算，均拒绝。未知分母为 N/A。 |
| 服务及回退成本 | 将目标 CPU 实测资源占用和请求量与有日期/币种/单位的租金、电费、折旧假设分列；按真实成功/自动通过请求数算每自动成功成本，失败、超时、检索、重试和云回退单列费用及分母。T19 API ledger 的 Search/Fetch/教师实际 token、invoice/未知成本要与 T20/T21 回退日志身份对账。 | 本地已有硬件按 0 元、未计 RAG/失败回退、把 tariff 估算写成 invoice 现金、空自动成功分母写 0、混币种/过期价或省略重试，均不得输出实测 unit cost。没有目标服务计费证据时给 N/A 与显式假设。 |
| 原始快照和复算 | 两边保存模型/量化/server、runner/规则、Gold、工作量、目标机、预算、T19 rate/invoice、原始尝试和回退记录 SHA；报告逐值指向来源并区分 `MEASURED_RESOURCE`、`ESTIMATED_RATE`、`INVOICE_DECLARED`、`UNKNOWN`。改任一 raw、费用行、模型或预算后重算应拒绝旧结论。 | 只重哈希比较报告的自报数字、只给总额没有类别与单位、用工程 smoke SHA 替代正式候选，均拒绝。无证据不生成胜者。 |

## 可复用夹具与固定版首批用例

- T18 的 `test_t18_benchmark.py`、`qa/test_t18_executor_qa.py`、`qa/test_t18_measure_qa.py` 已覆盖波次重叠、冷/热、失败分母与原始重放；T23 `qa/test_t23_cpu_gate.py` 覆盖批准链与计划 cell；T19 `test_cost_ledger.py`、`qa/test_t19_cost_ledger_qa.py` 覆盖 invoice/估算/NULL 与训练热账本。它们只可生成**自编工具夹具**，不可当真实成本或性能。
- 首批正/负例：相同目标主机/workload 的两份自编经验证报告进入配对消费器但输出 `SIMULATED`；交换 host、case、量化 SHA、同一模型不同路线、C4 非重叠、缺一桶、变更 raw 与 invoice；同预算且不同 tokenizer 实际长度仍留共同覆盖/单边超长；训练估算有值但发票缺失时现金与每有效样本为 N/A；严格 0.6B 与可选 0.8B 结论分开。
- 固定提交到达后先识别**实际实现范围**。现有 T19 只提供训练资源对账和 API 账本，`reconcile_training()` 尚无已审有效样本分母，deployment 现金/折旧仍为 `None`；现有 T18/T23 为分别的单候选目标门。比较工具若只拼这两类报告，可验绑定与缺口诚实标记，不能称完整成本实测或最终选型。
