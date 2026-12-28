# T11：无泄漏切分与训练数据打包

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：离线工具已独立QA通过并集成；真实Gold/校准/2000有效训练集为0，整项BLOCKED。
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

## 交付物

- 训练/验证/测试 manifest。
- 分布、长度及防泄漏报告。

## 验收准则

- [ ] 真实通过校验且去重的训练样本 0，低于 2,000 硬门槛；工具把原始、增强、独立来源和规范化去重后数量分别报告。仅重复原文的增强不计入硬门槛。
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
