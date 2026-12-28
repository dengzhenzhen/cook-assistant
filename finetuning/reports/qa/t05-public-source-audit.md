# T05 公开原文候选包独立 QA 审查

- 日期：2026-11-18；此项只审查 MAIN 提供的固定公开数据，不验收尚未提交的 T05 采集/导入代码。
- 被测文件：`/root/cook-assistant/finetuning/data/public-candidates/howtocook-58c1b9af7900a9489c340bca39ef94a9a62314b1.jsonl`，SHA256 `3eb2f3ac326a6501bd8adc173bb26277f446a466432e2038f24d5356041f2e34`；同目录 `provenance.json` 与 `LICENSE.howtocook`。独立对照 MAIN 保留的 `/tmp/recipe-distillation-public-candidates.stage.jsonl`（60 条 GitHub 连接器原始记录），未额外下载或复制全文进本报告。
- 结论：**60/60 条达到 T05 原文候选的数据完整性检查**：固定提交 URL、UTC 获取时间、逐字保留的 Markdown 正文、内容哈希、许可依据及至少一个材料段和操作步骤。此项可供 T05 导入链路复用，但不是 T05 全任务验收。

## 核查方法与实测

1. 逐行解析 60 条正式 JSONL、60 条原始 stage 记录和 `provenance.json` 的 60 个文件项，按 URL 一一对应；检查 URL/source ID/content SHA256 均唯一，分类计数与声明一致：水产 8、早餐 8、荤菜 9、半成品 8、汤 8、主食 11、蔬菜 8。
2. 对每条 `raw_text` 的 UTF-8 字节重新计算 SHA256，以及 Git blob `SHA1(UTF-8("blob <字节数>") + 0x00 字节 + 原文字节)`。60/60 与正式记录、stage 的 `text`/`git_blob_sha`/`expected_blob_sha` 以及 provenance 的 `content_sha256`/`git_blob_sha` 一致。这也证实导入包未裁剪、拼接或改写 stage 原文；不是搜索摘要。整体数据文件 SHA256 与 provenance 一致。
3. 逐条核对 `https://github.com/Anduin2017/HowToCook/blob/<固定 commit>/<编码路径>` 与 stage 路径，commit 均为 `58c1b9af7900a9489c340bca39ef94a9a62314b1`；`fetched_at` 在三处逐字相同且可解析为 UTC；provider 在 stage/provenance 均为 `github_connector`。`source_id` 与 `family_id` 均由单条 blob SHA 构成，因此 60 条维持各自来源，不把多篇正文拼为一条。
4. 逐条检查非空标题、`## 必备原料和工具`、`## 操作` 和编号步骤。60/60 具备这些结构；原文长度 467～4,767 字符，操作步骤 2～28 条。`LICENSE.howtocook` SHA256 为 `6b0382b16279f26ff69014300541967a356a666eb0b91b422f6862f6b7dad17e`，与 provenance 相同，文本为 Unlicense 声明；60 条的 license URL、`license_basis` 均指向同一固定提交的 LICENSE。许可核查限于仓库声明及文件一致性，不是逐贡献者法律审查。
5. QA Agent 定向检查结构边界 6 篇（非真人审核）：最短的《朱雀汤》《微波炉荷包蛋》《吐司果酱》、短操作的《鲣鱼海苔玉米饭》、标题前有空行的《煮锅蒸米饭》、短篇《冬瓜桑拿鸡》。它们都含实际材料与可执行操作正文；《煮锅蒸米饭》的标题前空行是原始 Markdown 格式，不能据此判为缺标题。《鲣鱼海苔玉米饭》仅列出拌饭两步，煮饭过程留在正文备注/其他做法中；原文虽完整，若下游需要独立完整的煮饭流程，应列入人工复核，而非从菜名或其他来源补写。

## 边界与后续

- 本批只有一个仓库、一个 GitHub 域名；未达到计划中每菜名 2～3 个**独立来源**的覆盖目标。60 条也不是 60 个已审核菜谱标签。
- `fetched_at` 和 provider 与 stage/provenance 相互一致，但本轮没有重新访问上游，因此不能独立证明实际请求发生的时刻；Git blob 校验确认本地 stage 与候选包的字节身份，不替代对上游提交的外部复查。
- 无 DeepSeek Search/Fetch 真实调用、费用或缓存命中证据；超时、429、空正文、失效 URL、重试与重复运行缓存须待 T05 代码及运行产物另验。无 T10 人工金标准或训练资格结论；provenance 已标明 `human_reviewed=false`、`training_eligible=false`、`gold=false`。
