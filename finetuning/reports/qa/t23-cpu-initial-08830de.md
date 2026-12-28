# T23 0.8B 目标 CPU 首验：`08830de`

- 固定 DEV `08830de694bbac6e20e51d5088dbb98848f32ed1`，独立 QA cherry-pick `765d10e`；唯一任务文档冲突保留 QA 分支的已集成主线文本，三个固定业务/测试文件取 DEV 提交。只做自编离线门控、raw 重放与旧 T18 回归；没有运行目标 CPU 或真实模型。
- 代码把 0.8B `t23-text-export-1` 的目标门放在独立 `t23_cpu.py`，复用 T18 测量器；旧 T18 `t17-export-1.0` 严格 0.6B 入口未修改。T01 预冻结主机/预算、≥30 次配置、量化 GGUF/server SHA、F16→Q8→Q5→Q4 阶段报告、RAG 单列开销的基本拒绝路径可达。DEV/独立测试里自编目标正例只检工具接线，不表示候选或主机合格。

## T23-CPU-QA-001（P1，OPEN）：目标门漏验合并和 F16 前两次质量批准

- 最小自编反例：`QUANTIZED_PENDING_REGRESSION` 0.8B export manifest 声明 Q4、模型/route/server hash，但**完全没有** `adapter_to_merged_approval`、`merged_to_f16_approval`；三个 F16→Q 档报告及选择声明使用自编一致的文件/hash，并隔离 T01、硬件和外部阶段重算。`t23_cpu.preflight()` 仍返回 target gate。`pytest --runxfail -k prequant_quality` 确认预期拒绝未发生。
- 预期：消费者重算/绑定从所选 adapter→merged→F16 到目标量化档位的完整阶段证据，至少拒绝缺前两次批准与其报告快照。生产 `t23_export.convert_f16/quantize` 本身有前置门，但独立目标消费器不能只凭自报 manifest 状态或后段报告把缺失上游证明的文件称为已审候选。

## T23-CPU-QA-002（P1，OPEN）：回放只核总数，可丢完整计划桶和并发 cell

- 最小自编反例：冻结 workload 含 `short`、`long` 两病例，T18 预期 `2 × 30 × (cold 1+2+4 + warm 1+2+4)` 共 600 attempt。改写 raw 为 600 条全部 `short`/并发 1，cold/warm 各 300，`long` 与并发 2/4 全无；重算 raw SHA、`summary`、manifest SHA 和 T23 目标 receipt，warmup 数仍为 6。隔离上游批准/主机预检后，`t23_cpu.verify_report()` **返回 `REVIEW_REQUIRED_TARGET_MEASURED`**；`pytest --runxfail -k replay_rejects` 确认预期拒绝未发生。
- 原因：`verify_report()` 只比 `len(raw)==projected_attempts`、总 warmup 数和重算聚合；`meets_target_budget()` 只检查 raw **已有** target profile group，不对照 workload 的每个 case/bucket、phase、concurrency 的计划矩阵。现有生产 `t18_run()` 循环会生成各 cell，但回放消费者无法发现丢 cell/错配病例后重哈希的产物；即使是采集/合并错误，也可能虚报目标覆盖。修复应逐个计划 cell 与病例核 ID、attempt/warmup 数和波次，而不只看总数或聚合声明。

## 已测与未测

- 定向命令：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/finetuning/.venv/bin/python -m pytest -q -rx finetuning/tests/qa/test_t23_cpu_gate.py finetuning/tests/test_t23_cpu.py finetuning/tests/test_t18_benchmark.py finetuning/tests/test_t18_measure.py finetuning/tests/test_t18_rag.py finetuning/tests/qa/test_t18_executor_qa.py finetuning/tests/qa/test_t18_measure_qa.py` → **43 passed、2 strict xfailed**。Ruff 检新业务/脚本/DEV 与 QA 测试 → **All checks passed**；`git diff --check` 通过。正向自编门确认最终量化报告改变后拒绝；RAG 候选无单列检索报告拒绝。T18 旧测量/回放邻近测试保持通过。
- 两模型**同目标主机、同 workload**的完整配对比较器未在本提交实现；当前仅 0.8B 单候选目标门，不能从两份独立声明推断公平性能差异。正式量化 0.8B、T01 冻结目标主机/预算、Gold/训练及 ≥30 次真实主要桶均缺，目标性能与严格 0.6B/0.8B 选型仍 **NOT_RUN / BLOCKED**。两项 P1 strict xfail 不计工具通过。
