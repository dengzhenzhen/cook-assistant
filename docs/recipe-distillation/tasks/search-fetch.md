# T05：搜索与完整正文采集

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：工具与离线导入已通过局部 QA，真实 DeepSeek Search 与 Fetch 已试跑。当前 10 条真实试采记录仍隔离，已有两个独立候选来源的菜名为 9/514，全量验收待完成。
- 范围：首版。
- 前置任务：[T02](./environment-lock.md)、[T03](./data-schema.md)、[T04](./name-catalog.md)。
- 负责人：DEV；开始日期：2026-11-18；采集实现版本：1.0。

## 任务描述

实现菜名到可追溯正文的采集链路，为标注和检索提供材料。

## 实现方案细节

1. 封装 Search 和 Fetch 接口，优先复用完整 search content，不完整才 Fetch；每菜名选择 2～3 个独立候选。
2. 按域名控制并发与限速，设置超时、指数退避、最大重试；缓存 URL 和内容哈希，记录调用数及用量。
3. 过滤登录墙、只有摘要、没有操作正文的页面；每个来源独立保存，不拼接配方。
4. 限定允许访问的 URL 协议，处理重定向与失效页面；内容作为资料，不执行其中指令；训练候选记录使用依据。
5. 采集时跳过明确禁止采集或本项目拟定用途的来源。公开可访问且授权未明的候选可继续采集到隔离区，记录原始链接、发布者、授权状态和已发现的声明；此类候选不计入正式覆盖，进入训练或发布前再核实该用途所需的许可。

## 交付物

- 采集命令及配置。
- 首批原文、失败清单和费用记录。

## 验收准则

- [x] Mock 小批运行覆盖成功、超时、429、404、摘要缺正文与非法跳转，记录可重试或终止状态；独立 QA 待验。
- [x] Mock 成功任务重复运行命中 SQLite 结果；仅有 1 个完整来源的不足任务也复用 Search 响应，不再次发起付费 Search。真实付费运行未执行。
- [x] 离线导入的 60 条公开原文候选逐条核对原文、URL、UTC 时间、内容 SHA-256、许可与 SQLite 任务，60/60 一致；这只证明 IMPORT 候选的来源字段，不证明 DeepSeek 实际抓取或每菜 2～3 个独立来源。人工质量审核仍待 T06/T10。
- [ ] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 负责人 / 日期：DEV / 2026-11-18；独立 QA 待验收。
- 配置及数据版本：`collection.py` 1.0、SQLite `collection_jobs` / `collection_attempts` / `collection_outcomes`；模拟结果标 `SIMULATED`。真实公开许可原文来自 `Anduin2017/HowToCook` 固定 commit `58c1b9af7900a9489c340bca39ef94a9a62314b1`，离线导入标 `IMPORT`，不计 DeepSeek 调用。上游根 LICENSE 在该 commit 声明 Unlicense；本批训练资格为 `false`。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests` → 89 passed；`UV_CACHE_DIR=finetuning/cache/uv UV_TOOL_DIR=finetuning/cache/tools UV_TOOL_BIN_DIR=finetuning/cache/bin uvx --offline --from ruff==0.14.5 ruff check finetuning/src/recipe_distillation/collection.py finetuning/scripts/collect_sources.py finetuning/scripts/verify_public_candidates.py finetuning/tests/test_collection.py` → All checks passed。`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/collect_sources.py --database finetuning/data/t05-public-candidates-final.sqlite import finetuning/data/public-candidates/sources.jsonl` → `imported: 60`, `errors: []`, `deepseek_calls: 0`；逐条 SQL/manifest 核对 60/60 URL、原文、哈希、UTC、许可、source/family ID 一致，任务数 60，API attempt 数 0。重跑同内容导入 → `imported: 0`。`/root/cook-assistant/.venv/bin/python finetuning/scripts/verify_public_candidates.py finetuning/provenance/t05_public_candidates/manifest.json finetuning/data/public-candidates/sources.jsonl` → `verified 60 public candidate originals; training_eligible=false`。未请求真实付费 API。
- 产物链接：[采集与导入实现](../../../finetuning/src/recipe_distillation/collection.py)、[命令](../../../finetuning/scripts/collect_sources.py)、[测试](../../../finetuning/tests/test_collection.py)、[不含正文的来源 manifest 与上游许可](../../../finetuning/provenance/t05_public_candidates/manifest.json)、本地忽略产物 `finetuning/data/public-candidates/sources.jsonl` 与 `finetuning/data/t05-public-candidates-final.sqlite`。
- 已知限制与后续动作：`deepseek` 命令默认零调用、零美元，须同时提供 `--allow-paid`、正数 `--max-calls` 和 `--max-cost-usd`，并仅从 `COOK_DEEPSEEK_API_KEY` 环境变量读取凭证；真实鉴权集成 **NOT_RUN / BLOCKED**。`import` JSONL 每行需 `url`、带时区 `fetched_at`、原文 UTF-8 SHA-256 `content_hash`、`license_basis`、`raw_text`；不将导入记录冒充 API 采集。同一仓库的 60 篇不能算每菜 2～3 个独立来源，故多来源验收 **BLOCKED**。这 60 篇尚未经 T06 清洗和 T10 人审，不是金标准或可训练样本。域名解析及服务端重定向最终落点无法从 Search/Fetch 响应完全证明，外部来源须人工复核。检测完整正文采用保守中文菜谱启发式，可能拒绝格式不同的合格页面。

QA 费用边界修复：库层 `DeepSeekClient.request` 与 `Collector` 均检查 `CallBudget` 模式；只有显式 `httpx.MockTransport` 可标模拟，LIVE 客户端不能搭配模拟预算。成功 Search 响应写入 SQLite `collection_search_cache`，不足 2 来源时重跑复用搜索候选，已缓存 URL 复用原文；不为凑数量重复搜索。`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_collection.py` → 21 passed；真实付费验证仍 **NOT_RUN**。

集成边界修复：T02 规定凭证只从环境读取。`collect_sources.py deepseek` 先检查 `--allow-paid` 与正预算，再读取固定环境变量 `COOK_DEEPSEEK_API_KEY`；缺失时只报告变量名，不读取 `.env` 或磁盘密钥文件。库层仍允许在内存中显式传入 key。修复后 `test_collection.py` → 22 passed，全 `finetuning/tests` → 97 passed，相关 Ruff → All checks passed。真实付费验证仍 **NOT_RUN**。

## MAIN组件集成记录

- T05工具开发b9c0c2c，QA4359f99（费用修复79f909e），集成0ef484a；28定向、259工具全套通过，真实IMPORT首次60/重跑0，0 API attempts。
- 主工作区集成回归361 passed、Ruff通过。仅组件通过，不标记全任务已验收；实际未完成项保留原门槛。

## 独立来源候选核对

现有 HowToCook 覆盖表中，宫保鸡丁和麻婆豆腐各有一篇正文。另找到中文维基教科书的同名页面，两篇均含材料与做法，可优先核对是否独立撰写。

| 菜名 | 候选原文 | 页面列出的修订 |
| --- | --- | --- |
| 宫保鸡丁 | [中文维基教科书](https://zh.wikibooks.org/wiki/食谱/宫保鸡丁) | 187578 |
| 麻婆豆腐 | [中文维基教科书](https://zh.wikibooks.org/wiki/食谱/麻婆豆腐) | 187581 |

通过 Wikimedia MediaWiki Action API 的 `query/revisions` 读取两份固定修订的主槽原始文本，均含材料与做法。宫保鸡丁正文 3359 UTF-8 字节，上游修订 SHA-1 为 `f3b7ffbe651d324f643c85e7ecc0515eb05a293f`。麻婆豆腐正文 932 UTF-8 字节，上游修订 SHA-1 为 `de5fa50561964e69da9bcd8a71dc2fc8a8c4f1fb`。

编辑历史分别返回 11 条与 9 条修订，最早可见的版本为宫保鸡丁 23178（2007-06-06 UTC）和麻婆豆腐 27284（2008-06-03 UTC），两份初版已含食谱内容。查询的编辑摘要没有明确转载声明。Wikimedia API 报告两个讨论页均不存在。宫保鸡丁正文未标注外部出处，麻婆豆腐外部参考指向同名维基百科条目。用配料和用量组合检索，未找到可确认的外部原始发布者。站点页脚标示 CC BY-SA 4.0。 [Wikimedia 内容许可条款](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use#7._Licensing_of_Content)

本地隔离试导入使用 `finetuning/data/public-candidates/wikibooks-pilot/sources.jsonl` 和同目录的 `sources.sqlite`。清单保留未修改的固定修订文本、固定链接、通过页面历史署名的依据和正文 SHA-256，标记 `training_eligible=false`。下载时核对两条上游 SHA-1，随后用 `collect_sources.py --database <试导入 SQLite> import <清单>` 导入 2 条，重跑新增 0 条，两次均无错误且 DeepSeek 调用数为 0。产物由 Git 忽略。试导入独立核对待做，正式覆盖数与任务状态待 QA 确认。

独立 QA 复核 `78e6b2e`，两条记录的固定修订号、正文哈希、带时区时间、许可和署名链接与 SQLite 一致。独立临时库两次分别导入 2 条和 0 条，两次无错误，数据库有 2 个采集任务和 0 个 API 请求。与固定 HowToCook 正文比较，两道菜的材料和做法均有实质差异，因此宫保鸡丁和麻婆豆腐各有两篇不同发布者的候选原文。该结果仅覆盖这两道菜。真实 DeepSeek 运行和全量多来源验收仍待完成。

### 批量覆盖初筛

从中文维基教科书 `allpages` 的「食谱/」前缀取得 202 个页面，无续页。以页面末段标题精确匹配种子菜名、标准名或别名，匹配 17 道菜。读取这 17 页的修订正文并核对上游 SHA-1，15 页通过现有采集器正文预检。京酱肉丝（141734）和啤酒鸭（78930）未通过材料标记检查。标题匹配只使用目录中已有的简繁写法，没有自动转换或模糊匹配。

| 正文预检通过的分组 | 菜名与固定修订号 |
| --- | --- |
| 与 HowToCook 覆盖表同名，共 9 道 | 蛋炒饭 182225、回锅肉 187571、水煮肉片 187574、宫保鸡丁 187578、麻婆豆腐 187581、梅菜扣肉 183214、热干面 188181、鱼香肉丝 187706、皮蛋豆腐 187583 |
| HowToCook 覆盖表无精确同名，共 6 道 | 青椒肉丝 187580、蚝油牛肉 183171、夫妻肺片 187575、红烧肉 182372、豆浆 178873、葱油饼 48795 |

同名比较前移除 HowToCook 标题末尾的「的做法」。这次初筛只补充候选修订索引，正文预检和同名均不能确认独立性。宫保鸡丁和麻婆豆腐已有上述独立复核，其余条目仍待逐页核对与导入。本次新增导入 0 条，付费调用 0 次。

### 第二批隔离导入

对其余七条 HowToCook 同名候选检查固定正文。水煮肉片含外站食谱链接，热干面历史中发现需追查的来源摘要且查询有续页，两者暂缓。蛋炒饭、回锅肉、梅菜扣肉、鱼香肉丝、皮蛋豆腐未在所查正文链接、编辑摘要和讨论页发现明确转载标注。五篇原文与对应 HowToCook 文本差异明显，作为候选进入本地隔离库 `finetuning/data/public-candidates/wikibooks-five/`。

五条清单保留固定修订、署名链接、UTC 获取时间和正文 SHA-256，下载内容与上游 SHA-1 一致。用 `collect_sources.py import` 首次导入 5 条、重跑新增 0 条，两次均无错误，DeepSeek 调用 0 次。清单标记不可训练。第二批仍待独立 QA，正式覆盖记录暂只计首批两道菜。

独立 QA 在 `7e6f251` 核对第二批 5 条的修订、正文 SHA-256、UTC 获取时间、许可和署名，与 SQLite 逐条一致。临时库首次导入 5 条、重跑 0 条，均无错误，采集任务 5 条，API 请求 0 次。五篇均与同名 HowToCook 正文有材料或做法差异。两批合计已有 7 道菜各有两篇不同发布者的候选原文。皮蛋豆腐正文较短，仍待下游质量审核。第二批固定修订的逐条远端复读未由 QA 单独执行，复核以采集回执与本地原文哈希为据。

热干面的历史修订 31608 有明确版权争议标注。尚未核实争议文本是否保留在固定修订 188181，继续排除出当前候选库。水煮肉片保留为待核对线索。

补查全部编辑摘要后，热干面共 92 条修订，其中 31608 和 31616 标注版权争议。通过 Wikimedia API 读取两处标注及其前一版本，与固定修订 188181 比较。去标点和空白后，四组字符相似度为 0.097 至 0.150，最长连续匹配均为 18 字符。当前文本与争议前后的版本差异较大，但该比较无法确认现版文字的外部出处，继续保留待核对状态。水煮肉片的 16 条编辑摘要未标注转载。正文指向的 5irecipe 页面未能通过公开浏览工具访问，按原 URL 检索也未找到对应授权说明。两条均未导入。

### 第三批隔离导入

对正文预检通过但 HowToCook 覆盖表无精确同名的 6 篇，核查全部编辑摘要和讨论页索引。未发现明确转载摘要，6 页均无讨论页。蚝油牛肉引用 5irecipe，红烧肉指向视频，两条留待核对引用关系。青椒肉丝 187580、夫妻肺片 187575、豆浆 178873、葱油饼 48795 四个固定修订通过上游 SHA-1 核对，进入本地隔离库 `finetuning/data/public-candidates/wikibooks-four/`。清单存有原文、固定链接、署名与许可依据、UTC 获取时间和 SHA-256，标记不可训练。

通过 `collect_sources.py import` 首次导入 4 条，重跑 0 条，两次均无错误，DeepSeek 调用 0 次。第三批待独立 QA。由于这四道菜在现有覆盖表上没有精确同名来源，本批不计入已有两篇候选的菜名数量。

独立 QA 在 `fd139a4` 复核 4 条清单和 SQLite 原文、SHA-256、固定链接、UTC 时间与署名字段。临时库重放首次 4 条、重跑 0 条，均无错误，4 个采集任务、0 次 API 请求。与种子别名和 HowToCook 覆盖表比对，这四道菜各补一份候选原文。豆浆原文包含白豆浆和黑豆浆两种做法，待 T06 核对拆分。独立 QA 未从上游重新下载固定修订，固定版本核对依据采集回执与本地哈希。三批累计 11 条候选通过本地独立复核，其中 7 道有两篇不同发布者候选。

补查未通过正文预检的两页，啤酒鸭正文使用「配料」作为标记，京酱肉丝有做法段但缺现有检查识别的材料词。两条仍未导入，待查材料结构和来源，避免仅凭栏目名称调整正文门槛。

进一步核对发现，啤酒鸭固定正文有主料、配料、调料和编号步骤，当前预检遗漏这种明确结构。已在独立开发树安排定向修复；其 8 条编辑摘要没有明确转载标注且无讨论页。京酱肉丝的做法将用料嵌在段落内，并附外站出处链接；仍需核对原文与引用关系，暂不纳入这次规则修复或导入。

DEV 提交 `2b9f894` 后，独立 QA 在 `66a9612` 运行采集定向测试 36 项通过，真实啤酒鸭固定正文通过预检。QA 另发现新增路径会接受「主料：待补充」配导航正文的摘要，已登记 `T05-STRUCT-QA-001`。该版本未集成，等待收紧规则后复测。

`6fd8885` 已通过原缺陷的独立复测，啤酒鸭固定正文仍可通过。定向结果 38 项通过、1 项已知失败。新缺陷 `T05-STRUCT-QA-002` 是两个连续导航条目可能因动作词子串被当成烹饪步骤，目前等待修复和独立复测，代码尚未集成。

`29b928c` 的独立复测 41 项及 Ruff 均通过。占位字段与导航列表两项缺陷已关闭，真实啤酒鸭和旧格式仍通过。合入 `main` 的版本为 `4543f11`，集成采集定向 39 项通过。使用本地隔离库 `finetuning/data/public-candidates/wikibooks-beer-duck/` 导入固定修订 78930，首次 1 条、重跑 0 条，无错误和付费调用。清单标记不可训练。导入记录待独立复核。

啤酒鸭独立复核主分支 `0e71602`：原文、哈希、固定修订、UTC 时间和署名字段与 SQLite 一致。临时库重放新增 1 条，重跑 0 条，均无错误或付费请求。HowToCook 的啤酒鸭和乡村啤酒鸭来自同一发布者，维基教科书正文与两篇均有实质差异，因此啤酒鸭增加一个不同发布者的候选。四批累计 12 条经独立复核，8 道菜已有两家发布者的候选。解析器独立回归与报告已集成 `ddad14f`，在主分支重跑 41 项通过。真实 DeepSeek 和全量覆盖仍待验收。

四批候选已汇总为 [固定来源索引](../../../finetuning/provenance/t05_wikibooks_candidates/manifest.json)。12 条记录均核对上游 SHA-1、正文 SHA-256、UTF-8 字节数和固定修订，索引保留各批的独立复核提交与许可依据。合并原文和 SQLite 保存在本地忽略目录 `finetuning/data/public-candidates/wikibooks-combined/`，整批首次导入 12 条，重跑新增 0 条，无错误、无付费调用。该合并重放由 MAIN 执行，独立验证见各批记录。

按种子标准菜名合并 532 条种子为 514 个检索组，再用组内原名、标准名和别名与两个候选库标题精确比对。以发布者为单位，8 组各匹配两家，58 组只匹配一家，448 组没有精确匹配。按缺口排序的本地索引为 `finetuning/data/reviews/t05-seed-source-gap.csv`，优先显示只差一家来源的 58 组。精确匹配没有进行模糊归并，结果只衡量当前两个离线候选库与种子目录的交集，不能替代真实搜索或来源验收。

补充搜索核对到英文 Wikibooks 两条完整菜谱线索：[咕噜肉](https://en.wikibooks.org/wiki/Cookbook:Sweet_and_Sour_Chinese_Pork)（修订 4519023）及[酸辣汤](https://en.wikibooks.org/wiki/Cookbook:Hot_and_Sour_Soup)（修订 4518420）。两页均有材料及步骤。英文正文不符合当前中文采集器的材料和步骤预检，且语言站点不可直接作为独立发布者计数。保留为来源线索，未翻译、未导入、未计入覆盖。中文维基文库《随园食单》可作另一候选来源，但古籍菜谱须逐条核对同菜、完整程度与转录版本，尚未计入。

对中文维基教科书 202 个索引标题补做 ICU 繁转简精确匹配，发现此前遗漏的火鍋（183305）和紅燒獅子頭（87846）。两条固定正文均与上游 SHA-1 一致。火鍋缺材料段，未通过预检。紅燒獅子頭通过正文预检，但列出三种做法，其中一处署名《清稗类钞》；需先查明各段来源及菜谱边界。未导入，发布者覆盖数未变化。

### 農業部臺東區農業改良場候选

开放数据目录 [41447](https://data.gov.tw/dataset/41447) 提供食谱出版物索引，JSON 主要是书名、年份和链接。另在同机构官网找到 [蔥油餅](https://www.ttdares.gov.tw/ws.php?id=4052) 单篇正文，含用料和六步操作，页面署名食谱示范为吳菁菁、楊玉華。使用机构的[网站资料开放声明](https://www.ttdares.gov.tw/ws.php?id=3346&print=Y)记录来源和署名，抽取文字和有序步骤，不收录图片。抓取 UTC 时间为 `2026-12-03T15:37:12.489459+00:00`，HTML SHA-256 为 `9848562b1da12a46f6fd718a231ddcc24d1605b0540d1a5ec343f002aa3d827a`，抽取原文 SHA-256 为 `e35a4632d8afaa40e5d6afb00f475dbb0c303432fb0ae29ce016a0c50ba0eccb`。

本地隔离目录 `finetuning/data/public-candidates/ttdares-pilot/` 首次导入 1 条，重跑 0 条，无错误和付费调用。标记不可训练，独立 QA 待复核其与现有 Wikibooks 葱油饼的内容差异、来源独立性和署名字段；暂不更新通过 QA 的双发布者数量。

独立 QA 在 `fa7791a` 对照原始 HTML，确认抽取材料、六步顺序、署名和两个 SHA-256 一致。清单与 SQLite 来源和原文一致，临时库首次 1 条、重跑 0 条，无错误或付费请求。Wikibooks 固定修订 48795 的葱油饼与本篇在用粉、醒面或煎制上有实质差异，计为第二家候选发布者。纳入第三个发布者后，514 个种子检索组各匹配两家、只匹配一家、零匹配分别为 9、57、448；新版缺口表为 `finetuning/data/reviews/t05-seed-source-gap-with-ttdares.csv`。这次固定页复核依赖保存的 HTML 与哈希。

同机构 [风味料理系列目录](https://www.ttdares.gov.tw/ws.php?id=1523&print=Y) 列 47 条。京醬肉絲蔥为近名，需要核对正文，八寶粥有正式正文但不在当前种子标准名目录内。本轮未追加导入。

臺東區農業改良場 [京醬肉絲蔥](https://www.ttdares.gov.tw/ws.php?id=4055&print=Y) 的正文是甜麵醬炒里肌肉絲，配蔥絲，作为京酱肉丝的近名候选。提取正文保留材料、腌料、调味料、五步做法及示范署名。抓取 UTC `2026-12-03T15:40:12.559458+00:00`，HTML SHA-256 `32161a52ec7fef7aa0a14e4a3e67e31b2a534045a29085ed4bcdd79450ea4581`，抽取正文 SHA-256 `73401ec5f1383effe639d1fb5e24ff539b2b23cb6e70048ef32791d10e4d18bd`。隔离目录 `finetuning/data/public-candidates/ttdares-pork-strips/` 首次导入 1 条、重跑 0 条，无错误或付费调用。标记不可训练；近名映射与来源待独立 QA，不更改精确匹配覆盖计数。

独立 QA 在 `d2cef2d` 核对官网页面、已保存 HTML、五步顺序、署名、哈希与 SQLite；临时库首次导入 1 条、复跑 0 条，无错误或付费请求。官网材料栏漏列步骤 1 引用的主料里肌肉丝、步骤 4 引用的辣椒丝，抽取原文如实保留了这一缺口。该记录继续保存在隔离库，作为京酱肉丝近名线索，不视为完整菜谱，不计入精确覆盖或训练候选。

已抓取臺東區農業改良場「風味料理系列」全部 3 页、47 个唯一条目。用 ICU 繁转简后比对种子原名、标准名与目录别名，精确命中仅已复核的葱油饼；另有 5 条标题包含三字以上的种子名或别名，涉及京酱肉丝、味噌汤、白切鸡（两条）和珍珠丸子。匹配清单在本地 `finetuning/data/reviews/t05-ttdares-recipe-index.csv`。近名需要正文核对，未由这次目录比对增加来源覆盖。

逐页检查其余 4 条近名线索。香蔥味噌湯（4053）、香椿白斬雞（3195）、紅刺蔥白斬雞（2423）的官网 HTML 有文字材料和三条有序步骤，保留署名后试导入 `finetuning/data/public-candidates/ttdares-variants/`，首次 3 条、重跑 0 条，无错误或付费调用。两道白斩鸡同属一家发布者、同一主体做法，主要变化是蘸酱，不可当成两家来源。三色珍珠丸子（3060）页未见完整文字步骤，暂缓。试导入标记不可训练，近名归属、原文完整性和 SQLite 仍待独立复核，精确覆盖数未变。

独立 QA 在 `63069c7` 核对这三条的已保存 HTML 与抽取的用料、三步顺序、署名、原文 SHA-256 和 SQLite。临时库新增 3 条、重跑 0 条，无错误、无付费调用。香葱味噌汤和两款白斩鸡分别是味噌汤、白切鸡的近名线索；两款白斩鸡合计只计一家发布者，仍不增加精确同名覆盖。

补查同站香草料理目录的 12 个标题，唯一的种子近名为 [迷迭香烤羊排](https://www.ttdares.gov.tw/ws.php?id=1525&print=Y)。正文含主料、调味料、四步操作及示范署名。隔离库 `finetuning/data/public-candidates/ttdares-lamb/` 首次导入 1 条、重跑 0 条，无错误或付费调用。UTC 抓取 `2026-12-03T23:50:40.919442+00:00`，HTML SHA-256 `19889de3dc987bd916633c56762cdafc37123e7b045638be529cea57edb1ff54`，正文 SHA-256 `6154a870ce6d48d84b0f9b45be22976b909fddc883da3df00ac2a2053c1c9855`。来源、完整性和近名映射待独立 QA，继续标记不可训练，精确覆盖不变。

独立 QA 在 `f277092` 复核迷迭香烤羊排的 HTML、材料、四步顺序、署名、SHA-256 与 SQLite。临时库首次导入 1 条、重跑 0 条，无错误或付费调用。与 HowToCook 的「煎烤羊排」在主要烹调方式上有差异，分属两家发布者，但两篇均是种子「烤羊排」的近名变体，精确覆盖不变。QA 未重新取得远端页面字节，网页核对使用保存的 HTML。候选保留待映射复核，未进入训练。

机构四批共 6 个来源已汇总为 [固定来源索引](../../../finetuning/provenance/t05_ttdares_candidates/manifest.json)，保留正式 URL、获取时间、网页和抽取正文的 SHA-256、种子映射类别、许可依据及独立复核记录。6 份原始 HTML 已从临时目录复制入本地忽略目录 `finetuning/data/public-candidates/ttdares-evidence/`，逐份核对复制前后哈希。4055 明确标注材料不完整，只有 4052 计精确同名覆盖，其余继续作为近名线索。

## 真实 DeepSeek 单菜试跑

使用本地配置中的 `COOK_DEEPSEEK_API_KEY`，仅注入单次采集子进程。葱油饼试跑预算最多 3 次、0.00225 USD。真实 Search 成功 1 次，直接提供 2 份通过正文启发式的候选，无 Fetch 请求。按当前官方单价，本地计费记录对应 0.00075 USD。候选域名为 baike.baidu.com 和 home.meishichina.com，来源独立性与使用许可仍待核对。产物位于本地忽略目录 `finetuning/data/t05-deepseek-pilot-aukvmtz2/`，未纳入训练。该试跑验证真实 Search 鉴权和入库链路；真实 Fetch、独立 QA、全量覆盖与账单对照仍待验证。T19 运行账本要求正数的训练时长上限，本次以 1 秒配置满足验证，实际训练 0 秒。

在同一试跑预算账本内，对已核公开葱油饼页面单独发起一次真实 Fetch，返回 HTTP 404，未得到正文，未增添候选。记录保存在 `finetuning/data/t05-deepseek-pilot-aukvmtz2/fetch-probe.json`。此结果证明已实际尝试 Fetch，成功取回正文仍待验证。首次 Search 的账本与候选已交独立 QA。

独立 QA 在 `0c77fd8` 核对首次试跑本地证据：Search HTTP 200，返回 10 项，2 项正文入库；缓存、来源 URL、正文哈希、任务和预算保留 ID 一致。费用为 0.00075 USD 估算，供应商实际费用字段为空。此复核未独立调用外部服务。原预算最后一次请求尝试 Fetch 中文 Wikibooks 麻婆豆腐，同样返回 HTTP 404；本地记录为 `fetch-wikibooks-probe.json`。三次请求预算已用完，两个 Fetch 均无可用正文；不计成功 Fetch 或新增来源。

为区分目标站问题和 Fetch 接口是否可用，另用单次诊断请求按官方接口取得 DeepSeek 自己的 Fetch 文档页，HTTP 200，返回 1,997 字符正文；估算 0.00075 USD，未核对供应商账单。该次为原试跑预算之外的独立诊断，结果保存在 `fetch-diagnostic.json`，未写入原采集账本或菜谱库。由此确认凭证和服务支持真实 Fetch，前两次 404 的具体原因仍未确认。菜谱正文的实际补抓入库仍待验证。

使用同一固定 Git 修订的啤酒鸭页面，分别以 GitHub 渲染页和原始文件地址作为预置候选，在两个独立单次请求预算内走正式 Collector 的真实补抓和 SQLite 记录路径。渲染页 HTTP 200、返回 673 字符，缺少材料段被拒绝，费用估算 0.00075 USD；原始文件地址 HTTP 404，未返回正文。这两次仅预置 URL 来验证 Fetch，没有生成或冒称新 Search 记录。两次均未入库，真实菜谱 Fetch 成功入库仍待验证。记录在本地 `finetuning/data/t05-deepseek-fetch-pilot-4r8dhi60/` 和 `finetuning/data/t05-deepseek-fetch-raw-899wy_f0/`。

将首次真实 Search 已返回的美食天下葱油饼 URL 预置为无正文候选，经正式 Collector 使用单次预算执行真实 Fetch。HTTP 200 返回 419 字符，通过正文检查并写入隔离库，结果为 1 条 `fetch_content`，估算费用 0.00075 USD。Search 与 Fetch 版本分别重算正文 SHA-256 均匹配各自数据库。此次只有一个预置 URL，采集任务按预期为 `insufficient`，不增加独立发布者覆盖。隔离库 `finetuning/data/t05-deepseek-fetch-search-result-jczzefbz/` 待独立 QA，使用许可、原页正文完整性和外部账单仍待核对。

独立 QA 对 `04d0d78` 验证 Fetch 的 HTTP 200、419 字符、账本保留 ID、SQLite 来源与任务。正文与 Search 的同 URL 项逐字一致，配料标题下实际为空。已安排定向修复完整性误收。查阅[美食天下用户协议](https://static.meishichina.com/v6/help/policy.html)，未找到适用于此项目的开放授权，继续隔离，不计正式覆盖或训练候选。

空材料段误收登记为 `T05-LIVE-QA-001`。DEV 固定提交 `fc4a667` 拒绝空的显式 Markdown 材料段和只有表头的材料表，真实 Fetch 反例被拒。DEV 定向 51 项及 Ruff 通过，HowToCook 351、Wikibooks 12 和机构纯文字 4 条通过采集预检。固定版本已交独立 QA，未集成。

固定修复 `fc4a667` 独立快照复测 43 项通过。真实空材料来源被拒，仅表头的表格被拒，完整表格和合法嵌套材料仍通过；351/12/4 条遗留来源的 T05 判定保持。主分支集成 `35f6400`，`T05-LIVE-QA-001` 关闭。旧隔离库保留为历史证据，未重用其中不完整正文。此轮未发起付费请求。

使用 `35f6400` 对地三鲜、凉拌木耳、小米粥做三菜真实试采。实际 3 次 Search 均 HTTP 200，存 6 条候选，无 Fetch，隔离库 `finetuning/data/t05-deepseek-coverage-tbr0sgzg/`，估算总费用 0.00225 USD，未对账。地三鲜和凉拌木耳各有两条 URL，但均属美食天下的桌面/移动子域，脚本错误地报告达到两来源。小米粥来自两个不同网站，许可和原作者独立性仍待核对。本轮不更新正式覆盖。DEV 已开始修复同站子域重复计数，保留现有收据。

小米粥的两条 Search 候选页面均未能通过浏览工具打开。查阅[下厨房用户协议](https://www.xiachufang.com/regagreement/)，没有取得适用于当前项目及该条菜谱的开放许可证明；小厨说也未查到可核对的页面授权。两条继续隔离，不计入正式覆盖。本轮未调用付费 API。

独立 QA 核对旧三菜库，确认两道菜各只有一家可识别平台，小米粥有两个域名候选。原 Search 缓存还保留地三鲜和凉拌木耳各一个其他站点的正文，可供固定修复后离线重算，避免重复付费搜索。地三鲜的北京旅游网候选仍待逐页核对原作者和使用许可，缓存命中不视为授权。[北京旅游网服务协议](https://www.visitbeijing.com.cn/service-agreement)

同站计数缺陷登记为 `T05-LIVE-QA-002`。DEV 固定提交 `875c7d5` 将已知美食天下镜像归入同一发布者组，未知主机只作为待核候选。旧成功任务重新运行时重算并在需要时复用 Search 缓存。保留原 URL、历史收据和主机限流。DEV 定向 86 项与 Ruff 通过，固定版本待独立离线重放。本轮无付费请求。

独立固定快照 `875c7d5` 通过 47 项定向测试及真实三菜库副本的零网络重放。地三鲜与凉拌木耳各复用原 Search 缓存取得第二个域候选，小米粥仍命中缓存。旧 6 条来源、3 个请求收据和原缓存字节均保留。合入 `31444a8`，`T05-LIVE-QA-002` 关闭。未知站点只按主机作候选计数，许可和发布者独立性仍需核对。零付费调用。

主分支 `31444a8` 离线重放副本已保存在 `finetuning/data/t05-deepseek-coverage-replay-31444a8/`。强制断网的测试传输未被调用，旧 3 次请求收据仍在，原 SQLite SHA-256 未变。两条新候选来自北京旅游网和下厨房，均标记 `host_only_unverified`；旧小米粥两条仍从缓存返回。该副本仅用于来源核对，未进入正式数据集。

复核重放补到的两页。[北京旅游网地三鲜](https://www.visitbeijing.com.cn/article/47Qmg7GvCaS)可直接读取，文章页标为站方原创，但页内转载署名条款与[站点授权声明](https://big5.visitbeijing.com.cn/website-statement)的书面授权要求不能证明具备本项目的再利用许可。[下厨房凉拌木耳](https://www.xiachufang.com/recipe/101887341/printable/)访问时进入人机验证，原文与授权未能独立核实。两条继续隔离，本次没有付费请求。

固定快照 `10daf7b` 完成 T05/T06 及 T08 校准邻近离线回归 143 项，JUnit `finetuning/artifacts/t05-live-targeted.xml` 无失败、错误或跳过。此快照的新全量验证仍待恢复：受审后端命令因自动审批用量限制未执行，锁定模型环境离线同步缺 `hf-xet==1.8.0`，旧独立冒烟回执的临时路径也已不存在。前一固定快照 `6d231f8` 的完整回归见进度记录。

自动审批恢复后，同一快照的后端全量重跑 154 项通过，报告为 `finetuning/artifacts/t05-live-backend.xml`。锁定模型依赖已启动在线恢复，后续需要重放独立模型冒烟并重跑本快照微调全量。

主分支离线合并核对首批 Search、成功 Fetch 与三菜重放副本，按 URL 和正文 SHA-256 去重得到 10 条真实试采记录；逐条重算哈希与 SQLite 匹配。以最新采集预检重查，9 条通过启发式，1 条缺材料段。记录在 `finetuning/data/reviews/t05-live-candidate-preflight-31444a8.json`；全部仍缺逐条许可核对，不进入训练。本轮未调用外部 API。

复查成批中文候选仓库。GitHub 元数据未为 [cooking-cookbook](https://github.com/chengpeiquan/cooking-cookbook) 和 [recipes](https://github.com/xiongwilee/recipes) 识别到许可证。[chinese-recipes-classic](https://github.com/biaji/chinese-recipes-classic) 标记 GPL-3.0，但 README 说明菜谱是 1963 年出版丛书的扫描识别整理，仓库标记不能证明原书文字的授权。三者暂未导入，未增加覆盖或付费调用。

复查 [云食册固定版本的图文做法设计记录](https://github.com/YunYouJun/cook/blob/e6c71a05540ec21c6397ae0dff34307a12c04da9/docs/decisions/0009-text-recipes.md)与[正文数据](https://github.com/YunYouJun/cook/blob/e6c71a05540ec21c6397ae0dff34307a12c04da9/packages/data/recipe-text.json)。该仓库有 MIT 许可文件；正文数据的 `source` 明确指向 HowToCook 及其提交 `0e106eea348c734fe1586f781202994439cf98a5`，设计记录说明正文由其 Markdown 转换产生。固定数据含 233 项，沿用 HowToCook 的发布者归属。本轮未导入该副本，独立发布者覆盖和付费调用均无新增。

复查四条批量候选。[厨房计划](https://proj.kitchen/)展示 341 道菜，页尾注明部分来自 HowToCook，逐条原始发布者尚未核清，仅保留为候选线索。[CookLikeHOC](https://github.com/Gar-b-age/CookLikeHOC)说明正文源自老乡鸡菜品溯源报告，暂未核实上游正文再利用许可。[下厨房研究数据集](https://counterfactual-recipe-generation.github.io/dataset_zh.html)说明 1,520,327 篇来自下厨房用户，并面向研究使用；发布页未提供可用于本项目的原作者授权证据。[biandang 数据说明](https://github.com/Liu-cloud136/biandang#数据集来源说明)声明 MIT 并要求署名，所列 6,351 道仅含食材清单，另一文件为带部分标签的菜名表，均缺 T05 所需做法正文。这四条线索本轮均未导入正式语料，无新增独立来源覆盖或付费请求。

厨房计划复核更新。公开 API 返回 341 个索引项，均只有 ID、菜名、分类和难度。检查[固定仓库 `faa89fa`](https://github.com/chenranj/proj.kitchen/tree/faa89fa8008a87b45c264078a3c960deb5470f05)，其 341 份 JSON 均含食材与步骤，但没有逐条来源字段。[首次成批提交 `ca015f4`](https://github.com/chenranj/proj.kitchen/commit/ca015f4)加入 342 份 JSON 及同批 HowToCook 导入脚本，父提交的文件树没有菜谱目录；脚本以 HowToCook 的 Markdown 为输入。[后续唯一触及菜谱的提交 `cc0a988`](https://github.com/chenranj/proj.kitchen/commit/cc0a988)移除一个重复项并区分六个显示名称。此证据无法将其中任一条归入已核实的独立发布者，本轮保留原覆盖并排除批量导入。

复查臺東縣衛生局的两份开放平台附件。两页资料卡均列政府资料开放授权条款第 1 版，实际 PDF 则存在版权限制文字，授权范围需以可追溯的官方说明厘清后再导入。用临时安装的 pypdf 7.2.0 读取：[《山海的恩典》177546](https://data.gov.tw/dataset/177546) PDF 39 页，第 27–32 页存在食谱、材料和步骤，第 37 页写明未经授权不得转载，文件 SHA-256 为 `a2c6ee3f060f111f3041d6b2a5a3dc7b9152e048a4bbeb6e125db89543acbda2`。[《傳統植物保健與飲食營養手冊》177379](https://data.gov.tw/dataset/177379) PDF 72 页，第 38 页可提取做法，第 72 页含版权限制文字，文件 SHA-256 为 `833bfee6020bc77da0c76236f5a08aadb11987d27780609fd9c817f16da438b4`。此外，[食農教育資訊整合平臺的站点声明](https://fae.moa.gov.tw/ws.php?id=64)对受保护正文设有授权要求，[《全穀雜糧食民曆》版权页](https://fae.moa.gov.tw/files/topics/4211/A02_1.pdf#page=71)另要求取得权利人同意或书面授权。上述附件本轮均未导入，无新增覆盖、无付费请求。

核查简繁标准化命中的两条旧线索。公开 MediaWiki API 返回当前固定正文，复算 UTF-8 SHA-1 均与上游一致；两页修订摘要分别为 2 条和 25 条且无续页，未发现明确转载摘要。[火鍋修订 183305](https://zh.wikibooks.org/w/index.php?oldid=183305)只有一段麻辣锅底提示，未提供完整火锅菜谱。[紅燒獅子頭修订 87846](https://zh.wikibooks.org/w/index.php?oldid=87846)有材料和三组做法，第一组明确引用徐珂《清稗类钞》，其余做法出处未核实，混合正文继续保留为线索。现有三来源缺口表对火锅和红烧狮子头均记录 0 个精确匹配发布者。本轮无新增导入、双来源覆盖及付费请求。

追查维基教科书红烧狮子头的第一组引文，在徐珂《清稗类钞》饮食类三的[固定修订 1740819「獅子頭」](https://zh.wikisource.org/w/index.php?oldid=1740819#獅子頭)定位到对应段落，[作品索引固定修订](https://zh.wikisource.org/w/index.php?oldid=2175944)标识原作公有领域。古籍段落自身说明材料和加热方式，未描述红烧所需的酱汁调味；维基教科书页面其他段落的用料及标题不能反向归给徐珂。因此古籍段落保留为历史狮子头线索，红烧狮子头的正式覆盖仍不计入这条，也不能将引文的两个网页算为独立来源。本轮无导入或付费请求。

对《清稗类钞》饮食类三章进行批量筛查。固定修订 [811889](https://zh.wikisource.org/w/index.php?oldid=811889)、[811896](https://zh.wikisource.org/w/index.php?oldid=811896)、[1740819](https://zh.wikisource.org/w/index.php?oldid=1740819) 的正文 SHA-1 均与上游一致。通过 MediaWiki 的 `zh-hans` 转换取得 859 个章节标题，使用种子标准名和目录别名精确比较，命中八道：山药粥、馒头、烧卖、汤圆、东坡肉、粉蒸肉、醉虾、醉蟹。其中只有粉蒸肉已有一个收录来源，古籍条目含两种做法，适合优先逐方核对并隔离试导入。其余七道在现有缺口表均为零来源；一些条目主要是食俗或简述，标题命中不能直接计入菜谱覆盖。本轮未导入、未调用付费 API。

粉蒸肉逐方核查。与本地 HowToCook 固定来源 `58c1b9a` 对照，古籍第一方用面酱、炒米粉和白菜垫底，第二方用酱曲与酒浸肉、盖荷叶蒸两小时；HowToCook 版本以生抽老抽、姜蒜及土豆或南瓜为主，蒸制时长也不同。试导入只截取[固定修订 1740819 的粉蒸肉段](https://zh.wikisource.org/w/index.php?oldid=1740819#粉蒸肉)，保持片段原字节，SHA-256 为 `b7354fa379a61e405e713c7de09753517f68552ab64170a3b669db08f7a06b79`。临时 SQLite 上采集命令退出 1，返回 `missing_ingredients_section`、导入 0 条及付费调用 0 次。食材确实写在古文步骤里；该失败暴露的是现有正文入口对连续古文的格式限制。本次保留真实拒绝结果，未修改原文或验收门槛，候选未计入双来源覆盖。

古籍隔离导入复查。固定 DEV `0bb68b4` 修复 `T05-PROSE-QA-003` 的阶段状态提前提交，前序 `8d8c1be` 的两项失败恢复及隔离缺陷已由独立 QA 关闭。MAIN 在 `0bb68b4` 的独立 Git archive 上重放原 QA 用例及采集、存储和清洗用例，共 113 项通过。最终阶段修复仍需 QA 单独签收，暂未合入。固定试验不改变正式覆盖。

古籍隔离导入三项事务缺陷已在 `0bb68b4` 通过独立 QA，共 152 项通过，报告 `ac8457c`。主分支合入至 `260e806`，采集、存储、清洗及教师邻近回归 130 项通过。以固定原文和行内证据在 `finetuning/data/public-candidates/wikisource-prose-pilot/` 首次导入粉蒸肉古籍原文 1 条，再跑新增 0 条，无错误或付费请求。该独立库继续隔离，尚无 T06 古籍清洗或正式覆盖验收。

从已核验上游 SHA-1 的《清稗类钞》固定修订 `1740819` 截取[东坡肉原文](https://zh.wikisource.org/w/index.php?oldid=1740819#東坡肉)，保留章节原字节。证据仅引用章节末尾实际烹饪段落，排除段内历史诗句。隔离库 `finetuning/data/public-candidates/wikisource-dongpo-pilot/` 首导 1 条、重跑 0 条，错误及付费请求均 0；正文 SHA-256 `0a51da936c14bf13b12a30c50d7230f7639624fc853cbf7bb24b39f17654e722`。现阶段保留为单发布者候选，未进入正式覆盖。

复查袁枚[《随园食单》公有领域说明](https://zh.wikisource.org/w/index.php?oldid=2264082)。五个固定修订 `1488906`、`7911739`、`7911742`、`7911748`、`9733386` 的完整正文 SHA-1 均与上游相符。简体化的 376 个标题与种子、别名精确匹配，命中粉蒸肉、茶叶蛋、醉虾。粉蒸肉与《清稗类钞》第一方共享肥瘦各半、炒米粉、面酱和白菜垫底的做法，来源独立性不足，暂不重复计数。茶叶蛋有真实材料和做法，但正文 43 字，醉虾正文 34 字，均低于当前导入长度门槛。本轮仅记录线索，未导入或调用付费 API。

筛查[《养小录》固定修订 2365344](https://zh.wikisource.org/w/index.php?oldid=2365344)及[《山家清供》固定修订 2621257](https://zh.wikisource.org/w/index.php?oldid=2621257)。正文校验值均与上游 SHA-1 一致，简体标题分别比对 300 项和 106 项。《山家清供》无精确匹配；《养小录》命中 3 道目前零来源的种子菜。醉虾、蒸腊肉的正文分别为 40 字和 53 字，低于现行历史正文导入门槛；醉蟹正文为 89 字，仍需明确用途和与其他古籍做法的独立性。本轮均保留为来源线索，未导入或付费。

2026-12-20 工程分支使用 XiaChuFang_Recipe_Corpus 的 train 前 18,000 行，180 页保存在 finetuning/data/app-2k-v1/pages。过滤得到 4,132 条候选，合并试采后 inputs.jsonl 有 3,504 条。按 Decision-026 隔离，未认定为正式授权来源。

离线重建 DEV 6607499，集成 799584e。独立 QA 2 项通过，使用缓存重建 3,504 条输入与原文件逐字节相同。原始缓存来自 Hugging Face datasets-server /rows，default 配置，train 分片，offset 为 0 至 17900，步长和 length 均为 100。请保留本地原页，远端内容可能变化。

```bash
D=finetuning/data/app-2k-v1
PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/rebuild_app_inputs.py --pages "$D/pages" --triage finetuning/data/t08-app-deepseek-initial/review-triage-78.json --reservations "$D/live/reservations.jsonl" --output "$D/inputs-rebuilt.jsonl"
cmp "$D/inputs.jsonl" "$D/inputs-rebuilt.jsonl"
```

### 2026-12-20 公开缓存与种子对照

以 T04 规范名和别名精确匹配缓存标题或 dish。180 页、18,000 行中匹配 1,330 行，剔除 128 行，保留 1,202 行隔离候选。514 个规范菜名中 295 个有候选，207 个同时具有多名作者与多份正文。按训练、验证与旧 78 条同名排除后，124 个菜名至少有两条候选、60 个只有一条、330 个没有可用候选。单一站点的不同作者不证明独立来源，新增正式覆盖为 0。缓存摘要 f3705a3c9dfc92f7bad83631b17494d0fc18ba95b438d5c936eb9df8c6287577。

本批训练与验证的标题及 dish 经 T04 别名归并后没有跨集精确交集。此检查无法排除所有语义近似。另查 2,000 条训练来源的 description，发现 xcf-1228（训练第 1433 行）注明转载需保留出处及相应链接。原始描述未作为教师输入，原页保存在本地 pages/001200.json。发布前需复核[该行来源](https://huggingface.co/datasets/xzm1999/XiaChuFang_Recipe_Corpus/viewer/default/train?row=1228)及上游要求，未经复核不得据此授予发布资格。没有发布权重或数据。

开发 bef817b，集成 341f94b。独立 QA 8 项通过，主分支、DEV、QA 实际输出逐字节一致。含 T09、T19 近期工具的定向回归 25 项通过。复现时选择新输出路径。

```bash
D=finetuning/data/app-2k-v1
PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/audit_cached_sources.py --pages "$D/pages" --data "$D/pack-v1" --triage finetuning/data/t08-app-deepseek-initial/review-triage-78.json --output "$D/quarantine-coverage.json"
```
