# T23 0.8B 目标 CPU 压测独立 QA 准备

依据已提交 MAIN `db6a87a`、T18 `cpu-benchmark.md`、T23 `model-comparison.md`、T01 `finetuning/BUDGET.md` 和当前 `t18_benchmark.py`。只读已提交内容；没有测试 DEV 草稿或启动压测。当前目标 CPU/硬门槛未冻结，真实 Gold、完整 0.8B adapter、正式量化候选及人审质量记录缺失，故目标验收 **BLOCKED / NOT_RUN**。已有未训练 adapter 的 BF16/Q4 单提示 CPU smoke 只证明本机工程兼容。

## 固定 0.8B 执行器到达后的验收矩阵

| 关卡 | 正向必须复核 | 最小拒绝反例 |
| --- | --- | --- |
| 候选及质量链 | 0.8B `t23-text-export-1` manifest 的选中 model/route/adapter SHA、冻结 T23 四组与 T16 validation/final assessment、T15 pilot、T23 adapter→merged→F16→目标 Q 档每阶段实际预测/来源审核/人工批准，同一 Gold 和规则；阶段报告从原始行重算且签收 hash 绑定。最终量化 GGUF、server、llama.cpp、模型 profile 均对实际文件 SHA。 | 原始 0.8B 权重、未训练 LoRA 工程合并、单条「好」输出、只报 SHA/`approved` 状态、错 route 或 0.6B 的 T17 阶段记录均不可进目标门；缺任何必要阶段或审核留 BLOCKED，不能凭最终 Q4 总分补齐。 |
| 严格 0.6B 隔离 | 原 T18 `t17-export-1.0`、T17 `compare_stages()` 和严格 0.6B 质量/候选入口保留原行为；0.8B 使用独立 T23 export/stage runner 与模型标识，并重放其 runner SHA。两模型最终报告单列，0.8B 不能成为严格 0.6B 达标结论。 | 将 0.8B GGUF 写入 T17 0.6B manifest 或让 0.6B 入口接受 T23 选择；模型名、revision、adapter、量化文件、runner SHA 任一交叉即拒绝。 |
| 同主机公平配对 | 两模型在同一冻结目标 CPU 型号/物理核/ISA/RAM/OS、相同 llama.cpp commit/server、线程/上下文/并发配置、同一文字 workload ID/原文/顺序及预登记长度桶运行；硬件与配置逐报告绑定。不同模型 tokenizer 的实际 prompt/output token 数和共同长度覆盖单列，超长病例留分母。 | 开发机工程报告冒充目标机、换模型后换主机/线程或删去不利请求、只用同 `max_tokens` 声称等文字覆盖、从单模型结果推另一模型性能均拒绝或标不可比。 |
| 完整分桶、冷/热与并发 | 输入/输出长度以实际服务 token 计数；每主要桶 × 目标配置有 ≥30 **attempts**，成功/超时/失败分母及未知输出桶分开。冷波每次启动新进程且每波冷启动只计一次；热请求在同一进程预热后执行。并发 1/2/4 依据每波单调时间戳证明真实在途重叠，按 wave cluster 计算 CI。 | requested `n_predict` 代替输出长度、并发 4 实际串行、失败 warmup 后仍发布 measured wave、超时和进程失败从 N 中删除、同波 4 次冷启动重复计数、单一波次 bootstrap 冒充独立样本均拒绝。 |
| 延迟、资源与预算 | 原始 per-attempt SSE/最终帧、TTFT、总延迟、prompt/decode tps、排队与超时；连续慢分片也受整请求 deadline 和进程 watchdog。过程峰值 RSS、冷加载、P50/P95、timeout rate 按相同 cell 核；T01 预冻结 CPU/内存/延迟/线程/量化/并发/输入输出上限与实际目标 host 比较。RAG 候选的 T13 合格索引、同 workload 的检索开销单列。 | 缺目标预算、`-ngl` 非零、用空/全失败桶报 0ms 或 100%、只把客户端 TTFT 当模型 prefill、漏 RAG 开销、超过硬限仍自称合格均 fail closed。工程 scope 只能返回工程状态。 |
| 原始记录与重放 | 不可覆盖版本，保存 config、workload、server/GGUF、阶段批准、host、T01 预算与测量源码 SHA；`verify_target_report` 从 raw/warmup JSONL 重算固定 N、分桶、波次重叠、CI 和目标门。两个模型逐项给实际样本数、效果差异与不确定性，不从参数量推断。 | 换一行 raw/失败状态/时间戳、删 warmup、改模型或预算/阶段 report 后只重哈希 manifest、重复 attempt ID、改变模型选择却复用旧报告，重放须拒绝。 |

## 首批固定版测试设计

1. 从现有 `finetuning/tests/qa/test_t18_executor_qa.py`、`test_t18_measure_qa.py` 的自编 raw/wave 夹具与 `test_t23_export_preflight.py` 的路线证据出发，分别构造 0.8B **工程 scope** 正例与目标 scope 缺质量/预算负例；所有模拟记录标明不能作为真实压测。
2. 对当前 T18 代码的架构分界设回归：`_target_gate()` 目前硬限 `t17_export.EXPORT_VERSION` 并调用 T17 `compare_stages()`，适用于严格 0.6B。新 0.8B 入口须验证 T23 manifest/version、T23 `compare_stages()` 和逐阶段批准，同时保留旧分支；不得仅删除版本门让两种产物混用。
3. 固定版通过后再测同主机、相同 workload 的双模型报告比较器：故意交换 route/GGUF、改 host、少一长度桶/一冷波/一失败、把并发波改成非重叠、换阶段 report/hash，确认固定分母和证据重放拒绝。只有目标机、真实候选与 ≥30 次主要桶完成时才可评估实际 SLO。

以上是待验清单；未提供固定 DEV SHA 前不作工具通过或模型选型结论。
