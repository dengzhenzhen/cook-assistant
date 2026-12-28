# T11 独立 QA 验收矩阵（固定实现提交前）

- 日期：2026-11-19；依据固定 `split-augment.md`、总方案、T06 clean/family 结构、T10 `REVIEW_GUIDELINES.md` 与 Gold exclusion 格式。T11 尚无指定固定实现提交；本报告只作只读准备，不测试 DEV 未提交代码。

## 固定版到达后的反例与验收

| 关卡 | 独立 QA 检查 |
| --- | --- |
| 先分组后增强 | 同一原文的 source version、转载、改写和噪声增强全部继承有效 T06 family/近重复簇，并在分组切分后才生成变体；人为让增强样本落到另一集合应拒绝。跨 train/validation/test/challenge 做 source ID/version、raw/clean hash、family ID 和近重复扫描，人工复核可疑跨组。 |
| Gold 排除 | T10 `exclusion.jsonl` 每条的 request SHA-256、source ID/version、raw/clean hash 和有效 family 均排除训练及 RAG 答案示例。`source:null` 的菜名无来源 Gold 仍有 `request_sha256`，同请求及其增强/等价变体不能绕过排除。旧 Gold 若失败样本改作训练，必须新 Gold 版本移除并保留旧快照。 |
| 数据资格 | SIMULATED、self-authored fixture、缺真人审核、T09 quarantine、未许可或仅候选原文均不得发布为训练样本。300–500 真 Gold 与 T06 真人校准关卡未过时，2k 打包应明确失败或只产不可训练预览。 |
| 数量与配比 | train 至少 **2,000 条实际通过校验**的记录；独立来源数、原始人工审核数、增强数、失败/隔离数分别报告，不能用重复变体冒充独立来源。核对正常 50%、噪声 20%、多阶段/设备 15%、缺信息/菜名/非菜谱 10%、检索干扰 5% 的计划配比或记录有依据的调整与每类实际分母。 |
| 固定 seed | 固定输入 manifest、seed、版本、规则和 tokenizer 后在两个新输出目录重跑，sample ID、分组成员、messages 字节与哈希一致；同版本拒绝覆盖，输入内容或规则变化需升版。 |
| 挑战集真未见 | 未见菜名及未见来源须在 train/验证前冻结目录；使用别名、规范化菜名、source 域/仓库和 family 交叉核对。仅随机分行或把同菜不同拼写称作未见应拒绝。报告各挑战类别数量，空类别不能宣称覆盖。 |
| 内容与长度 | 每条训练 messages 含完整原文、任务模式和答案；增强后重新验证食材数量、原文明示时长、依赖方向、资源与 T07/T09 约束。使用 T02 固定的**真实 tokenizer 与聊天模板**测输入/目标 token 分布，目标答案不得截断；过长样本分流并计数，不能只按字符估计。非思考模式与训练/推理模板一致。 |
| 输出与泄漏证明 | train/validation/test/challenge 清单、来源与 family 映射、Gold exclusion 交集检查、类别分布、长度分布、隔离清单和固定哈希齐全；抽样回溯 source→clean→T08/T09→T10 审核。Gold 不进入 RAG 答案示例，检索负例与 Gold 不共享原文/近重复答案。 |

## 现有真实证据与阻塞

- T05 351 条为单 HowToCook 仓库/域名的**未审核原文候选**；T06 同池 clean 351、单篇簇 351、复核队列 100 对均待人审。`human_reviewed_pairs=0`，暂定阈值 0.88 未校准，`training_eligible=false`。
- T08 真实教师配对/标签未运行；T09 目前只有自编候选的工具回归。T10 真人 Gold **0**，双审 **0**，当前审核工具初验尚有 QA-001/002 待修。T10 快照与有效 exclusion 清单未生成。
- 因此目前没有可发布的 2,000 条合格 train、真实挑战集或可靠 Gold 排除证据。固定实现的合成测试只能证明工具逻辑，不能替代人审、实际 tokenizer、真实质量和跨来源覆盖。
