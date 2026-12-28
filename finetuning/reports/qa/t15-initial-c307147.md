# T15 固定版 c307147 独立 QA 初验

- 日期：2026-11-20。固定 DEV `c307147`，QA cherry-pick `009afb8`。使用已锁定 Qwen3-0.6B **真实本地 tokenizer** 与 FT 固定 `.venv`；仅自编格式快照/外部前置声明，未加载权重、启动 optimizer、训练或联网。实际 T11 合格 train 0、真人 Gold 0、冻结预算 0；真实 adapter/恢复/吞吐/质量 **NOT_RUN / BLOCKED**。
- 结论：模板掩码局部通过，缺 Gold 的 CLI 训练前拒绝；T15-QA-001～003 为新发现，**预检工具未通过**。所有完整格式 fixture 的 `training_eligible`、Gold300、train2000、approved_by 都是测试自编声明，不能当作真实训练资格。

## T15-QA-001（P1，OPEN）：真实 T11 source-backed JSON 身份键使预检崩溃

- 复现：T11 `build_examples()` 内存里 `source_key=(source_id,version)`，写入 JSONL 后自然成为 `['qa-source-train',1]`。自编完整 source-backed direct/layered 四 split、真实固定 tokenizer，运行 `test_t11_source_backed_rows_are_accepted_by_preflight`。
- 预期：预检接受 T11 生产者的 source-backed JSON 形状并检查同源配对；如果资料不合格，应有稳定 ValueError 门控。
- 实际：`preflight()` 把 list 放进 `set` 键，`TypeError: unhashable type: 'list'`，尚未检查预算。源支持的主要训练样本路径不可用。CLI 仅捕获 TypeError 以外的错误，可能直接 traceback；本次没有触发任何模型/optimizer。

## T15-QA-002（P1，OPEN）：实际 train 1 条可被 manifest 声明为 2,000 条

- 复现：两条路线各四个 split、每个 split 1 个 source-free 非成功自编样本；文件 count/SHA 与 manifest 一致，`split_counts.train=1`，但 `coverage.train_validated_distinct_count=2000`。合成 Gold/baseline/预算前置声明全部显式猴补或自编，真实 tokenizer 仍执行。运行 `test_preflight_recounts_distinct_train_rows_instead_of_trusting_manifest`。
- 预期：T15 训练前独立核实际有效非重复 train ≥2,000；或核 T11 manifest 覆盖数和 `train.jsonl` 实数、sample ID/规范化输入一致。不得单信可更改的 coverage 整数。
- 实际：`preflight()` 返回 `readiness=PRECHECK_ONLY_NO_TRAINING`，未拒绝 1 行与 2000 声明的矛盾。该模拟不满足真实 Gold/人审，因此不证明目前能启动真实训练；证明内部 2k 门槛可被一致 hash 的新 manifest/预算声明绕过。

## T15-QA-003（P1，OPEN）：NaN 当前累计费用绕过 checkpoint 预算

- 复现：自编 checkpoint 上次 `elapsed_seconds=10`、`spent_usd=0.1`，当前恢复请求 `elapsed_seconds=11`、`spent_usd=NaN`。运行 `test_resume_rejects_nonfinite_current_budget_values`。
- 预期：当前与保存的累计时长/费用都必须是有限、非负数；未超批准剩余额度才能恢复。
- 实际：`value < old` 和 `spent_usd >= max_spend_usd` 对 NaN 均为 false，`validate_resume()` 不报错。此为预算绕过的纯算术复现，不涉及真实训练。

## 已证实的局部能力与边界

- 使用固定 tokenizer 路径 `/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b`，`load_pinned_tokenizer()` 校验 `tokenizer_config_sha256` 与 chat template SHA；T11 `messages()` 生成真实 system/user/schema prefix。用户文本包含字面 `assistant` 与 `<|im_start|>` 时，`mask_assistant_answer()` 的 prefix token 全 -100，assistant 全答案与 EOS 全计分，模板尾部 -100；双样本 padding 的 label -100/attention 0；长度上限减一直接拒绝，不截断目标。
- `prepare_pilot.py` 在缺真实 Gold manifest 时 exit 2，报 `T10 frozen gold manifest is absent`，无 adapter/optimizer 产物。DEV 自编 4 测中 3 通过；其真实 tokenizer 测试硬编码当前 checkout `finetuning/models/qwen3-0.6b`，QA 独立工作树无该 ignored 模型文件，故 1 项在 QA 路径失败。独立 QA 通过环境变量 `COOK_DISTILL_TOKENIZER_DIR` 明确指向同一固定模型并实际运行，未把 skip 当验证。
- `trainer_configuration()` 可构造 TRL/PEFT 配置，但当前交付仅 preflight，没有 optimizer/adapter checkpoint 写入、真实 resume、token/s/显存测量或可执行 early-stopping callback。该部分按 T15 原任务 **NOT_RUN/未交付**；Toy/Mock 不替代模型恢复。测试集是否只最终使用、A/B 性能收益和退化切片均不能在当前人审/预算状态下验收。

## 验证

```text
COOK_DISTILL_TOKENIZER_DIR=/tmp/recipe-distillation-dev/finetuning/models/qwen3-0.6b PYTHONPATH=backend:finetuning/src /tmp/recipe-distillation-dev/finetuning/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t15_pilot.py
1 passed, 3 xfailed

同命令加 --runxfail
3 failed, 1 passed；精确失败依次为 unhashable list、DID NOT RAISE（2k重算）、DID NOT RAISE（NaN预算）

UV_CACHE_DIR=/tmp/recipe-distillation-qa-ruff-cache UV_TOOL_DIR=/tmp/recipe-distillation-qa-ruff-tools uvx --offline --from ruff==0.14.5 ruff check finetuning/tests/qa/test_t15_pilot.py
All checks passed
```
