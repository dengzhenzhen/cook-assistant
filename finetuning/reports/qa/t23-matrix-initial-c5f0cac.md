# T23 0.8B 四组生产接线首验：`c5f0cac`

- 业务固定 SHA `c5f0cac59a4d5f2fb4cb1ef4720834fd7f7320f5`；QA cherry-pick `0a3b388`。只检本提交的 T14/T16 0.8B 执行入口；跨模型比较消费器尚未提交，**不列为本轮代码缺陷**。
- 局部结果：T23/T16/T14 既有定向 **44 passed**、变动源/脚本 Ruff **pass**；新增 QA 自编 validation/base+RAG 两路线产物、T23 full pilot adapter 路线声明/PEFT 加载调用和 final freeze 先行检查 **3 passed**。真实 Gold 0、训练 adapter 0、四组质量及实际模型评测 **NOT_RUN / BLOCKED**。Toy adapter/runner 仅验证接口和守卫，不证明真实 adapter 或人审。

## T23-MATRIX-QA-001（P1，OPEN）：0.8B RAG 提示 token 上限可被绕过

- 复现：锁定 Python 3.10 / Transformers **5.3.0** 载入固定 Qwen3.5 tokenizer；调用 T14 `route_request({mode:'extract_text', text:'鸡蛋' * 300}, 'direct', [], {}, IndexConfig(), RoutingConfig(max_prompt_tokens=256), tokenizer)`。原始 CLI 等价执行返回 `state=ready`、`prompt_tokens=2`、无 terminal；同一实际消息用 `native_input(..., model='Qwen/Qwen3.5-0.8B')` 得 **2657 token**，已超 256。
- 根因：`rag_routing._token_count` 对 `tokenizer.apply_chat_template(..., tokenize=True)` 直接求 `len()`；5.3 返回有两个字段的 `BatchEncoding`，长度为字段数，而实际 token 在 `input_ids` 中。0.6B 旧 4.57 tokenizer 返回 list，旧路径未触发。影响 0.8B T14 路由硬上限、prompt delta/长度分桶和后续输入公平性；当前可能让超长文本送入模型。
- 预期：按真实 `input_ids` 计数，超限返回 `prompt_over_budget`/`needs_human_review`，保留该病例分母。QA 用例 `test_qwen35_actual_tokenizer_refuses_rag_prompt_over_hard_cap` 在真实锁定环境 **strict xfail**；本轮未改业务。

## 两路线完整 pilot 预算可达性

- T23 v2 `_reserve_full_pilot` 对同一审批身份只允许一个 0.8B `FULL_PILOT`；T16 fine-tuned producer 与 `VerifiedAdapterRunner` 要求 `direct`、`layered` 两个各自 route 匹配的完整 pilot adapter。同一审批先为 direct 保留后，layered 必然 `already reserved`。
- 两个不同路径、各自合规冻结的审批文件**能分别保留**两个路线，故不是绝对无法生成两 adapter；QA 自编边界严格测试通过。当前没有将这两份审批聚合成同一 0.8B 试验上限，并与严格 0.6B 两路线的 trial/GPU 小时做成对核验的协议，故不能以此证明 T23 “两模型等额试验”门槛。需在后续比较消费者或预算协议中明确跨路线/跨模型总额；本项记为 **P1 待实现证据门**，不把第二审批视为已证明公平。

## 已验证守卫和未验范围

- 新 T23 CLI 明确只允许 0.8B baseline；原 T16 默认仍要求严格 0.6B。validation 沿用 T11 review pair，final 必须有冻结 validation 选择。缺 freeze 的真实 CLI exit 2 `final Gold inference requires prior frozen validation decision`，无输出目录。
- 自编 positive 路径按 T23 0.8B 选择 text tokenizer，产生 direct/layered base 和 RAG 四份逐行文件及 model revision binding；自编 T23 full manifest 的 wrong-route adapter 拒绝，正确 route 进入 PEFT `from_pretrained` 调用。该用例对 PEFT 加载注入 Fake，不能证明真实 adapter 可用；真实 adapter 尚不存在。
- 当前 T14 仍由 0.6B 计数函数计算 0.8B 长度（见 QA-001）。0.8B 实际 native runner 的默认 Qwen3.5 模板不传 Qwen3 专属开关；模型特有真实模板/执行记录和跨模型 RAG chunk 逐条对账待真实输入与下一比较消费者。
