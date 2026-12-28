# T15 双路线 2,000 条自编样本预检串联

- 日期：2026-11-20；固定业务版本 DEV `a033f25`（QA 对应 `356b4c1`）。只读 FT 固定环境与锁定 Qwen3-0.6B **真实 tokenizer**、T11 当前 `messages()`/回答验证、T15 当前 `preflight()`；未加载模型权重为推理/训练对象、未创建 optimizer、未运行训练或联网。
- **范围：纯工具正负线路 PASS，真实训练资格/LoRA 任务仍 BLOCKED。** 外部 T10 人审 Gold、T12 模型基线和冻结预算的真实性在本测试中显式 **Mock**；`training_eligible`/`approved_by` 是自编格式字段，不代表真人签署。真实 Gold0、2k 合格 train0、批准预算0。

## 正向线路

- 每条路线构造 **2,000 条实际 JSONL train 记录**，另各 1 条 validation/test/challenge；两个 pack 的来源/请求/拆分身份相同，路线分别 direct/layered。类别精确为 normal 1000、noisy 400、complex 300、missing 200、retrieval_negative 100；规范化输入各不重复。
- 每行经真实 T11 `messages(request, source_text, route)` 生成 system/user/schema、T01 非成功答案与 sample ID 哈希；使用真实 tokenizer 计算模板长度和 mask，且 T15 正向预检逐行再次检查消息、答案种类、sample ID、非重复、类别比例、完整 token 预算、跨路线配对。所有文件 count/SHA、manifest、模拟 Gold/基线/预算 SHA 绑定一致；模型文件仅由 preflight **流式 SHA 读取**，没有加载模型或训练。
- `preflight()` 返回 `readiness=PRECHECK_ONLY_NO_TRAINING`，`paired_input_count=2003`；direct/layered pack manifest SHA 各自独立。此返回值只证明实现不是永远 fail，不意味着样本得到外部人审或实际可训练。

## 同规模负例

- 修改 direct train JSONL 的一个字节而不更新 manifest → `snapshot hash mismatch`。
- direct train 从 2000 减至 1999，同时正确更新文件 SHA/count 和 split_count → `T15 train needs 2000 actual records`，不能以旧 coverage 自报数过关。
- direct 首行声明 `token_counts.total_tokens=4097`，更新文件 SHA → `T11 sample exceeds T15 context`；不会截断答案继续训练。
- 只把预算上限由 1.0 改为 0.1 → `T15 training budget is not frozen for these exact inputs`。
- layered 第一条替换为另一条**格式合法**的独立请求/消息/答案/sample ID，类别总数仍不变、文件 SHA 更新 → `T15 A/B packs differ in original input, augmentation or split`。

## 验证与未测

```text
COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_preflight_2k.py::test_2k_synthetic_wiring_reaches_precheck_only_ready
1 passed in 161.38s

COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_preflight_2k.py::test_2k_synthetic_wiring_rejects_hash_count_length_budget_and_unpaired_inputs
1 passed in 240.51s

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t15_preflight_2k.py
All checks passed
```

两项测试合并执行时模块 fixture 可复用一次；上列为实际分开执行结果。T15 目前只有预检、掩码、配置与恢复校验，尚无完成训练执行器、真实 adapter/checkpoint 恢复、验证早停或吞吐/质量收益证据。本测试不将模拟 `READY` 升格为整项验收。
