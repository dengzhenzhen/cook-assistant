# T11：无泄漏切分与训练数据打包

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：T06 校准已签收。工程包 2,000 条训练、16 条验证。正式发布待 Gold、防泄漏及挑战集验收。
- 范围：首版。
- 前置任务：[T06](./clean-deduplicate.md)、[T09](./semantic-validation.md)、[T10](./gold-review.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

发布首轮 2,000 条有效训练样本及独立验证、测试集。

## 实现方案细节

1. 先按 family_id 分组切分，再生成增强；近重复、同原文改写和 文字错别字与排版噪声不跨集合。
2. 按总方案比例组织正常/噪声/复杂/缺失/检索负例；增强后重新校验数量、时长与依赖未被破坏。
3. 明确训练、验证、测试 ID 清单；保留未见菜名及未见来源子集，划分规则不能只依赖随机行抽样。
4. 导出聊天 messages、任务模式和答案；记录 tokenizer 后长度分布，超长目标分流，不直接截断。

### App 导入样本的隔离要求

- 每条待打包记录保留原始签收来源家族、App 请求模式、规范化请求摘要和教师回执摘要。修复与搜索后续同时保留父回执身份及其来源家族。搜索后续使用多份资料时保留每份来源身份。
- 同一来源家族、同一规范化菜名请求或同一调用链的所有阶段分到同一集合。搜索后续关联多个家族时，将这些家族与调用链合并为一个划分单元。修复请求内含前一次模型结果，不能单独划分。
- T10 冻结排除清单覆盖原文、同源版本和规范化菜名。审查记录或结构通过的采集回执在满足本任务全部准入条件前保持待审或待打包状态。

## 交付物

- 训练/验证/测试 manifest。
- 分布、长度及防泄漏报告。

## 验收准则

- [ ] 正式发布的训练样本 0，低于 2,000 硬门槛；工具把原始、增强、独立来源和规范化去重后数量分别报告。仅重复原文的增强不计入硬门槛。
- [ ] 工具会对 Gold source/family/request/hash 与跨集合近重复阻断；真实 T10 Gold、T06 校准和后续 RAG 索引尚无产物，端到端防泄漏未验收。
- [x] 自编 fixture 验证固定 seed、family 先切分后增强得到相同样本 ID/内容；真实 manifest 重打包待数据齐备。
- [x] 验证、产物与未通过项如下。

## 完成记录

- 2026-11-19 QA 修复：打包样本保留原始 T01 请求身份，name-only 负例进入实际泄漏扫描与覆盖统计；无来源查询按目录规范菜名/别名统一 family 与跨 split/Gold 排除，保留有来源菜谱原有来源/家族/正文规则。冻结 Gold 读取逐条验证 canonical request hash 及 source/exclusion 的 ID、版本、family、raw/clean hash 一致；文件哈希本身不足以防止内容误配。此处验证内部一致性，不认证外部文件来源真实性。自编 fixture 的外部人审、Gold 数量关卡模拟不构成真实训练资格。

- 2026-11-19 协议补正：当前 `t11-response-1.1` / `t11-system-v2`，旧 v1 提示词保留。每条实际 user 消息含 route 对应的 T07 成功 JSON schema 与裁剪后的 T01 非成功 schema。schema 哈希与新提示词哈希进入样本及包 manifest，token 长度用完整消息计算；T07 输出合同仍为 `1.0`。

- 负责人 / 日期：DEV / 2026-11-19；独立 QA 待进行。
- 配置及数据版本：`t11-1.0` 打包、`t11-response-1.0` 响应协议、`t11-system-v1` 非思考提示词；固定 seed `20261119`，训练/验证/测试 family 候选 80/10/10，挑战来源与菜名另行保留。训练最终通过校验且规范化去重的样本目标类别 50/20/15/10/5，最多偏差 5 个百分点；真实数据是否达标未测。初版 DEV 曾误把 2,000 门槛解释为原始样本数，现按 T11 原文修正为最终去重有效样本；尾部空行增强规范化后不增加有效数。
- 验证命令与结果：`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_split_pack.py` → 8 passed（自编 fixture）；全量 `finetuning/tests` → 176 passed；`finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests` → All checks passed。`PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python -c 'from pathlib import Path; from recipe_distillation.split_pack import load_pinned_tokenizer, _token_counts; from recipe_distillation.training_protocol import messages; t,m=load_pinned_tokenizer(Path("finetuning/models/qwen3-0.6b"),Path("finetuning/environment.json")); chat=messages({"mode":"extract_text","text":"番茄炒蛋：鸡蛋2个，炒2分钟。"},"番茄炒蛋：鸡蛋2个，炒2分钟。","layered") + [{"role":"assistant","content":"{}"}]; print(m); print(_token_counts(t,chat,"{}"))'` 用本地固定 Qwen3-0.6B tokenizer → prompt 284、答案 1、全聊天 287 token（仅自编短输入）。无 Gold 的 `pack_training.py` 烟测 → exit 2 `T10 frozen gold manifest is absent`，未创建输出目录；没有真实训练包。
- 产物链接：[切分/泄漏与长度工具](../../../finetuning/src/recipe_distillation/split_pack.py)、[响应协议校验](../../../finetuning/src/recipe_distillation/training_protocol.py)、[非交互CLI](../../../finetuning/scripts/pack_training.py)、[配置](../../../finetuning/configs/t11-pack-v1.json)、[系统提示词](../../../finetuning/prompts/t11-system-v1.txt)、[自编测试](../../../finetuning/tests/test_split_pack.py)、[说明](../../../finetuning/README.md#t11-split-and-training-pack)。
- 已知限制与后续动作：T06 100 对真人校准、T08 真实教师标注、T10 300–500 冻结 Gold 均未完成；发布入口全部 fail closed。351 篇公开候选来自同一仓库，不能算未见来源挑战；目前无多来源可验收覆盖。真实 tokenizer 长度分布、2,000 条训练集配比与近重复/家族跨集合报告 `NOT_RUN`。RAG 索引尚未建立，T11 只导出 Gold 排除清单且不写 RAG 示例，未来 T13/T14 必须应用该清单并复测近重复。训练回答正例保留 T07，非成功保留 T01 status/error/空 Recipe，供 T12/T14 复用；不改 T08 教师协议。

## MAIN组件验收记录（2026-11-19）

- DEV最终版本`5188e9e`；独立QA`3c72555`；MAIN集成`fab4d29`。T11-QA-001～007全部关闭，T11/T08独立定向80 passed，Ruff通过。
- [独立最终报告](../../../finetuning/reports/qa/t11-final-retest-5188e9e.md)区分真实tokenizer、合成pack串联和真实数据发布。集成全回归565 passed，详见[集成报告](../../../finetuning/reports/split-tools-integration.md)。
- 仅组件验收；真实Gold0、T06校准0、2000有效train未发布，真实全量防泄漏/比例/挑战集和RAG消费端NOT_RUN。上文开发阶段待QA记录为历史，不勾选真实产物验收。

## App 调用链分组实测

`f18f04a` 独立复测 81 项通过，集成至 `dd31c7b`。使用 `finetuning/scripts/app_exclusions.py` 和签收数据核验 5 份回执，输入及结果分别在 `finetuning/data/t08-app-deepseek-initial/exclusions-input-v1.json`、`exclusions-v1.json`。4 份待审核回执归为 3 组，玉米饭原文与同名请求同组，蛋挞修复关联初始失败请求，北非蛋单独成组。另 1 份预选材料对照回执已排除。真实训练集与金标准尚未划分。

- 重新验证 79 份调用链记录，对照排除 1 份，其余 78 份待审回执归为 77 个隔离组。结果保存在 `finetuning/data/t08-app-deepseek-initial/exclusions-v3.json`，尚未分配训练集和评测集。

## 2026-12-17 App 本地试跑数据

本地文件 `finetuning/data/app-smoke-v1.zip` 和同名目录未纳入 Git。按 `exclusions-input-v3.json` 重验 79 条回执及调用链，重建结果与 `exclusions-v3.json` 一致。在 Luna 初审未见明显问题的 15 条中，去掉与正文同源的纯菜名路由。保留的 14 条分属不同家族。将 11 条正文按回执摘要升序排序，用 Python Random(20261120) 打乱，前 4 条验证，其余 7 条配合 1 条最短修复样本训练，另 2 条修复备用。输入取 request_payload.messages，答案取重验后 training_projection 的 UTF-8 紧凑排序 JSON。

QA 在独立归档核对原文、URL、组、回执、请求、答案和文件哈希。训练最长 2454 token，验证最长 2722 token。所有训练和验证样本通过实际模板掩码校验。仅供流程试跑，真实 T11 发布计数不变。复跑命令见 finetuning/README.md。

对照包 `finetuning/data/app-smoke-v2.zip` 将答案顶层字段顺序改为 App 提示词中的顺序并重算 token 数。两个版本的同一回执不得合并计数。压缩包 SHA-256 如下。

- v1 `c0c59692d700345d3dcc5338f77c79fed102a9c7a2eaf1d4989a786a0085c0a9`
- v2 `0ca670d06442c3208d2dd53bf2f7595719fd19af184022df5995a07f5ab036e8`

### 2026-12-20 App 工程打包

DEV 77c171b，集成 9ab70e3。独立 QA 3 项通过。真实中间快照 481 条合格，其中 73 条执行可选字段规范化，未达到 2,016 条时只写 unpublished.jsonl 和 report.json。原始响应不修改，空 max_holding_seconds 和食材 note 的移除值记录在 removed_optional_fields，重新走 App 解析、资源和掩码检查。按来源组、来源 ID、URL、正文、答案和提供方响应 ID 防重，按组摘要排序。该检查不能证明菜谱语义全部正确。

在仓库根目录执行，OUT 必须指向新目录。采集中先快照完整 JSONL，正式打包等采集进程退出。

```bash
D=finetuning/data/app-2k-v1
OUT=$D/pack-v1
finetuning/.venv/bin/python finetuning/scripts/pack_app_sft.py --inputs "$D/inputs.jsonl" --records "$D/live/records.jsonl" --output "$OUT" --normalize-optional --app-defaults
```

DEV ec2b4d6，集成 c6bfc41。QA 12 项通过，独立打包与主分支均为 2,034 条合格。按 Decision-027，380 条合格数据有规范化记录，193 条拒绝，剩余 18 条合格数据未入选。主分支逐行重验 App 解析、摘要、来源组、回执、来源 ID 和 URL，2,000 条训练和 16 条验证无交叉，做法三元组跨集最大 Jaccard 0.07143。训练最长 2,525 tokens，验证最长 1,865。训练中 101 条按缺失人数处理，全部标记估计。验证中无默认值修订。正式 Gold 未建立。
