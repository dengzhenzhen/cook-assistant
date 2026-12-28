# T06 离线校准报告独立 QA 准备

范围：基于主分支 `6c73731` 的 T06/T08 任务与现有协议，只准备验收；DEV 校准报告尚无固定提交，本次未执行其代码或真人审核。

## 固定输入与当前状态

- T06 351 来源队列版本 `howtocook-351-v1`：`review_pairs.jsonl` 100 对，SHA-256 `e30a6d3c387d242331d2000cde627b5e729ef0b3f66da29ac2d4e31d2f3febf7`；`clean.jsonl` 351 条，SHA-256 `90ef8f1f0f451f1a03c87794f976a29e479bf8f124cc42a477a524f6099efca9`。原始 60 来源队列是另一不可变版本，不能混算。
- 该队列现有人审 **0/100**，暂定阈值 `0.88`，`threshold_human_calibrated=false`、`training_eligible=false`。100 对待审队列不是 100 对真人决策。原 T06 manifest、provenance、raw/clean、队列须保持原字节与 SHA，不得在出报告时改写。
- 现有 `import_pair_reviews.py` 将完成的工作表行按 `(left,right)` 及来源 ID/版本绑定回原队列，拒绝重复、未知对、无标签/审阅者/时区；输出采用不可覆盖创建。T08 live 门另要求带原 T06 manifest/provenance、clean/queue/decision 哈希、逐对审核与签收的完整证明，并复算错误数。工具无法证明外部 reviewer 身份或实际审核过程。

## 固定提交到达后的独立检查

| 关注点 | 正向验收 | 负向反例与预期 |
| --- | --- | --- |
| 来源/版本 | 仅由指定 T06 manifest 与 provenance 定位 clean、100 对队列；每对 task、source ID、source version 与 clean/raw hash 能回到固定输入 | 混入旧 60 队列、换 source version、改 clean 或 queue 一个字节、改 manifest/provenance SHA 均拒绝或标不可签收 |
| 完整性 | 100 个不同队列 pair 各有一个 `same`/`different` 决策、reviewer 与带时区时间；报告逐项列出已审/待审、重复、未知 | 0/100、99/100、重复一对补足行数、未知 pair、空 reviewer、无时区、无效标签均不得产生签收/校准完成状态 |
| 阈值/错误数 | 在报告记录候选阈值及对每个已审 pair 的预测，按 T08 live 门公式 `predicted_same = exact or similarity >= threshold` 复算误合并与漏合并；保留分母和边界 pair | 改自报错误数、阈值 NaN/Infinity/布尔/越界、把未审当 `different` 或以队列数量作已审分母均拒绝；`same_original_family` 触发的 T06 聚类边另列，不能悄悄混入与 live 门不同的公式 |
| 签收/下游 | 只有完整真实决策、人工签收、决策文件 SHA 与逐对统计一致时才可准备 T08 `t06-human-calibration-1` proof；报告区分校准统计与训练资格 | 无签收或自编 `human_reviewed=true`/签字字符串不能作为真实审核；T08 live、训练、Gold 不得因工具正例自动放行 |
| 产物 | 报告/证明写新路径、可重放原输入哈希与规则版本；二次同版本运行拒绝覆盖或产物确定性相同 | 覆盖或就地修改原 `review_pairs.jsonl`、`clean.jsonl`、raw/manifest，或报告缺来源路径/哈希，均不验收 |

测试设计：用小型自编队列做 0、99、100、重复、错版本、坏哈希、阈值边界与误合并/漏合并重算；同时对本地固定 351 manifest/文件只读核数与哈希。自编完整证明只验证消费公式，不计真人 100 对。固定 DEV SHA 到达后才运行新入口、记录退出码、产物与复测结论；真实人审及阈值校准目前 **NOT_RUN / BLOCKED**。
