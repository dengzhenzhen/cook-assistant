# T23 0.8B 四组接线、消费者及 token 计数复测

- 固定业务提交：`c5f0cac` → `964ea9016cbf605c07c72c108cb2ec924cdf7ef6` → `5aad2236144ba0768dba2a49c6bf0be2237e3fe1`；QA 依次取版为 `0a3b388`、`c48de94`、`a1dce1f`。消费者只比较已经各自核过的矩阵，不选择胜者。仅自编病例和本地固定 tokenizer；真实 Gold/adapter/四组模型评测 **NOT_RUN / BLOCKED**。

## T23-MATRIX-QA-001（P1）关闭

首版 `c5f0cac` 的严格反例曾在锁定 Transformers 5.3 下显示 `route_request` 以 `prompt_tokens=2` 接受实际 **2657 token** 的 0.8B 提示，超过 256 上限。`5aad223` 改为取 `BatchEncoding.input_ids` 的长度，并只对 Qwen3-0.6B 列表路径传 `enable_thinking=False`。独立 QA 删除 xfail 后在真实固定 0.8B tokenizer/5.3 环境 **5 passed**：同一 300×“鸡蛋”病例现返回 `prompt_over_budget`/`needs_human_review`；旧 0.6B list tokenizer 仍正确计 4 token 并传非思考参数。没有以 Toy tokenizer 代替该 0.8B 原反例。

## `964ea90` 消费者边界

- `compare_four_arm_matrices` 分别调用现有 T16 `compare` 重审四组 × direct/layered，并核共同 `stage/dataset_sha256/rules_provenance/case_count`、各 arm 实际模型名及 RAG `index_documents_sha256` 与已审核实验索引一致。病例按 request/source 身份、Gold、模式、切片和顺序配对；不同 tokenizer 指纹允许各自保留，不把等 token 上限当作等文本覆盖。
- 对每条有序 `used_sources`，消费器从实际 T13 文档重算 source ID/version、raw hash、角色、索引 chunk 边界及片段内容 SHA；同索引下换片段顺序、版本、range、内容会不同或拒绝。QA 新自编原文反例覆盖这些情形并通过。ready RAG 要求实际消息 hash；无结果/终态必须没有模型消息与来源。输入差异列 `input_mismatches` 并使状态 `BLOCKED`；`winner` 仍为 `None`。
- 工具契约是对受守卫 T16/T14 持久化产物的**重算消费**，不能认证外部真人身份或证明 Toy runner 真曾推理。真实 Gold、T11 review、T15 两路线完整 adapter、来源支持审核和 T13 合格索引都未到齐；未运行真实消费 CLI 或宣称跨模型质量可比。

## 运行记录与待解决关卡

- 根固定 FT 环境：`PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python -m pytest -q finetuning/tests/test_t23_matrix.py finetuning/tests/qa/test_t23_matrix_wiring.py finetuning/tests/test_ablation.py finetuning/tests/test_ablation_execution.py finetuning/tests/test_rag_routing.py finetuning/tests/qa/test_t16_ablation.py finetuning/tests/qa/test_t16_wiring.py finetuning/tests/qa/test_t14_routing.py` → **52 passed, 1 skipped**（根环境 Transformers 4.57，跳过仅锁定 5.3 真 tokenizer 用例）。新增来源消费器 QA 加入独立定向 → **12 passed, 1 skipped**。固定 5.3 环境调用同一 QA 测试（只从根环境提供 pytest 模块，优先使用 5.3 已锁依赖）→ **5 passed，0 xfail**。Ruff 针对变动生产/开发测试/QA 文件 → `All checks passed`。
- T23 v2 单审批只保留一个 0.8B `FULL_PILOT`，而 T16 fine-tuned 四组需 direct、layered 各一份。QA 验证不同、各自冻结的审批路径可以分别保留两路线，故 adapter 生产**可达**；当前无聚合两个审批并核 0.6B/0.8B 同试验次数与 GPU 小时的总账门。该公平性证据缺口仍为 **P1 待补**，不随 QA-001 关闭。
- 严格 0.6B T16 默认入口仍拒 0.8B，T23 新入口只允许 0.8B；缺 validation freeze 的 final CLI 在 Gold/模型访问前 exit 2，无输出。上述正向 adapter 用例注入 Fake PEFT 只核 route/manifest 责任链；真实 0.8B 完整 adapter 加载、原模型/微调四组、双模型逐病例质量、发布选型均未运行。
