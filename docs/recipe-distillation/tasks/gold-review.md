# T10：人工审核与金标准集

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：离线审核与冻结工具已独立QA通过并集成；真实真人审核和300–500 gold为0，整项BLOCKED。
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
