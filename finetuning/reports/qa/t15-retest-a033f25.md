# T15 固定修复 a033f25 独立复测

- 日期：2026-11-20。固定 DEV `a033f25`，QA cherry-pick `356b4c1`；前置固定 `c307147`、`312b428`、`86093f8`。使用 FT 固定环境、只读 T02 真实 tokenizer、T11 真实模板和自编格式快照；没有模型加载/optimizer/训练/网络。真实 train 0、Gold 0、冻结预算 0；adapter/吞吐/质量仍 **NOT_RUN / BLOCKED**。
- 结论：**T15-QA-001～003 反例全部严格通过，离线 preflight/掩码/预算工具局部 PASS。** 中间版 001 的 1 行自编 pack 不再期望 READY；现在明确通过 source_key 形状检查后因 `<2000` 稳定拒绝。没有以模拟外部声明证明真实训练资格。

## 精确复测

- **001 CLOSED**：T11 JSONL source-backed `source_key=['qa-source-train',1]` 由 `_source_key()` 规范成 `(source_id,version)`；同样 fixture 经 `preflight()` 不出现 `TypeError`，因实际训练仅1条而给 `ValueError: T15 train needs 2000 actual records`。固定 DEV 测也覆盖非法 bool 版本值。
- **002 CLOSED（局部）**：两路线每条 train JSONL 各1行、SHA/count一致，coverage 自报2000，`preflight()` 独立数真实行后拒绝；不再把清单自报数当达标。源码继续核规范化输入去重、类别比例与 coverage 对账、messages/答案/sampleID。由于真人 pack 不存在，未执行真实 2k 全通过路径；该路径仅在开发自编测试中被局部模拟。
- **003 CLOSED**：当前累计费用 NaN 和 checkpoint 保存的历史费用 NaN 均被 `validate_resume()` 拒绝；布尔金额配置也拒绝。恢复剩余时长/花费只在格式线路检查，未恢复真实 optimizer、scheduler、RNG 或 adapter。
- **真实 tokenizer/模板**：T11 固定 system/user + 字面 `assistant`/`<|im_start|>` 用户原文仍全部 -100；assistant 答案与 EOS 计分，模板尾/padding -100、padding attention 0；超长拒绝无截断。DEV 原测试现接受 `COOK_DISTILL_TOKENIZER_DIR` 指向同一真实已锁文件，不依赖 QA checkout 中忽略的模型文件。构造 TRL/PEFT 配置不代表训练完成。
- **真实前置**：`prepare_pilot.py` 缺 T10 Gold 时 CLI exit 2，无模型/optimizer 产物。没有冻结真人 Gold、T06 校准、T11 合格2k、T12真实原模型基线或批准预算；真实 T15 必须继续阻断。

## 验证

```text
COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_pilot.py finetuning/tests/test_pilot_training.py
11 passed（torch 提示 NVML 不可初始化；未使用 GPU）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t15_pilot.py
All checks passed
```

真实 2,000 合格训练、A/B 同源完整 pack、人工 Gold、测试/挑战隔离、验证早停、真实 checkpoint 保存重载、累计预算恢复及目标 CPU/模型质量均未运行。此次只验固定离线工具和已锁 tokenizer 行为。
