# T05：搜索与完整正文采集

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：工具/IMPORT局部QA通过；DeepSeek真实调用和每菜多独立来源未完成，整项BLOCKED。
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
