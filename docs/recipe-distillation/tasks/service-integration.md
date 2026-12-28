# T20：后端接入、校验与回退

[返回总方案](../../RECIPE_DISTILLATION_PLAN.md#10-任务索引与执行顺序)

- 状态：后端本地识别工具已集成。正式启用待 T16 候选与 T18 目标机验收。
- 范围：首版。
- 前置任务：[T09](./semantic-validation.md)、[T14](./rag-routing.md)、[T16](./ablation-decision.md)、[T18](./cpu-benchmark.md)。
- 执行前填写：负责人、开始日期、产物版本与实际验证命令。

## 任务描述

把通过评测的本地推理接入现有菜谱识别链路，保留失败处理和人工确认。

## 实现方案细节

1. 抽象识别 provider，在现有 DeepSeek 适配附近加入 local provider；响应转换为既有 Recipe，不改变现有调度职责。
2. 配置请求超时、并发队列、输入上限、Schema 约束和语义校验；缓存键包含原文/检索快照/模型/Schema 版本。
3. 按规则触发待确认、云回退或资料不足，不依赖模型自报置信度；云回退明确受部署配置控制。
4. 保留来源、估计字段、失败码和用户修正记录；模型与规则版本一并追踪，避免记录原始隐私内容到默认日志。

## 交付物

- 本地 provider 与部署配置。
- 端到端回归和故障处理说明。

## 验收准则

- [ ] 覆盖本地成功、校验失败、超时、资源繁忙、离线及云回退失败路径。
- [ ] 保存菜谱仍通过现有 Recipe 校验，依赖与连续组在生成计划时完整传递。
- [ ] 切换本地/云 provider 可回滚，缓存不会跨版本误命中。
- [ ] 将实际验证命令、结果、产物路径和未通过项附到本任务；未执行项不能标记通过。

## 完成记录

- 负责人 / 开始日期：DEV，2026-11-30。开发基线 `e343f75`。
- 配置及数据版本：待填写。
- 验证命令与结果：待填写。
- 产物链接：待填写。
- 已知限制与后续动作：待填写。

- 集成前后端基线在 `a3dcbbb` 工作区运行 `.venv/bin/python -m pytest -q backend/tests`，102 项通过、退出码 0。本地 JUnit 收据 `finetuning/artifacts/qa-backend-pre-t20-a3dcbbb.xml`。本轮工作区已有用户的 `backend/service/__main__.py` 修改，测试期间保留。

- DEV 额度中断后，MAIN 接手已保存的首版并修正测试夹具的路径、契约、登录和生命周期初始化。在独立开发分支提交 `a0a0d07`，后端全量 107 项通过，收据 `finetuning/artifacts/qa-t20-dev-handoff.xml`。已交给独立 QA；正式候选尚未启用。

### 首版接入配置

- 服务配置使用 `COOK_AI_PROVIDER`，默认值为 `deepseek`。候选通过正式验收后，才可设为 `local` 并提供 `COOK_LOCAL_RELEASE_MANIFEST`。本地推理端点通过 `COOK_LOCAL_BASE_URL` 配置，首版只允许数字回环地址上的 HTTP 服务。
- `COOK_LOCAL_TIMEOUT_SECONDS`、`COOK_LOCAL_MAX_OUTPUT_TOKENS`、`COOK_LOCAL_MAX_CONCURRENCY` 和 `COOK_LOCAL_MAX_QUEUE` 控制本地资源上限。发布值待目标机验收。云回退由 `COOK_CLOUD_FALLBACK_ENABLED` 单独控制，默认关闭。
- 首版配置和发布验证仍在独立 QA。配置项在此用于说明待测试的接入接口，正式上线由 T21 灰度和回滚流程处理。

- 独立首验 `9fee5b9` 共 10 项通过、3 项严格预期失败，分别涉及发布证据、总超时及云回退失败。修复提交 `d1ba0c6`、`6a9c4ee`、`f46a400` 已进入独立复测。[首验报告](../../../finetuning/reports/qa/t20-initial-a0a0d07.md)

- 独立 QA `3201838` 关闭总超时和云回退两项缺陷，13 项通过、1 项发布门严格预期失败。发布证据复算 `d1ba0c6` 及配置范围绑定 `01884c0` 单独复测。[已通过的独立复测](../../../finetuning/reports/qa/t20-timeout-fallback-retest-f46a400.md)

- 独立复测 `ece2a0f` 关闭 T20-QA-001，15 项通过。缺少四组原始证据的 T16 声明及零测量的 T18 声明均拒绝。完整真实发布正向验证仍待上游数据。[发布证据复测](../../../finetuning/reports/qa/t20-release-evidence-retest-d1ba0c6.md)
- 固定提交 `8e1f69b` 启动受管 llama-server；`a68171b` 在启动失败或取消时释放后端资源。MAIN 在本机用固定 Q5 原模型验证临时认证及子进程回收，后端全量 109 项通过，另有启动失败清理定向测试通过；新版仍待独立复测。

### 部署准备与故障处理

候选完成真实评测后，由发布审核员创建 `t20-release-1` 清单，记录 `approved_for_runtime`、候选及路线、审核身份、说明和带时区时间。清单记录当前规则及路由 prompt 的 SHA-256。以下每项证据使用 `{"path":"<绝对路径>","sha256":"<64 位摘要>"}` 记录。原始评测输入与输出应保留在清单引用的原位置。

| 用途 | 清单键 |
| --- | --- |
| T16 评测重算 | `t16_final_spec`、`t16_final_matrix`、`t16_final_assessment`、`t16_validation_freeze` |
| CPU 预算与模型 | `t18_target_report`、`t01_frozen_budget`、`model_gguf` |
| 运行时检索与模板 | `t13_index_manifest`、`tokenizer_config`、`environment_lock`、`catalog`、`t14_routing_config` |

启动本地模式前，将 `backend` 与 `finetuning/src` 加入 Python 搜索路径，并在同一后端 Python 环境安装锁定的本地推理依赖。选择一个未占用的数字回环地址及端口作为 `COOK_LOCAL_BASE_URL`。后端自行启动在 T18 验收的二进制和 GGUF，在认证与就绪检查通过后才接收导入任务。按冻结目标设置输出 token 上限，并发和超时上限不得超过已验收值。

使用独立测试环境做故障演练。端口冲突、运行证据校验失败或启动超时应使本地模式启动失败。推理后端退出后，未完成的导入应保留稳定失败码。云回退仅在部署配置显式允许且设置凭据时使用。回退失败保留 `cloud_fallback_failed` 及触发原因。切回 DeepSeek 时使用 `COOK_AI_PROVIDER=deepseek` 并按 T21 流程验证导入和缓存。正式发布流程尚待真实候选和目标机报告。

- 受管进程独立复测 `53cae22`，19 项通过。主分支集成回归后端 118 项、微调 733 项均通过。因微调虚拟环境缺 FastAPI，联合收集失败后按已有两个环境分开重跑；T20 独立断言原样归入 `backend/tests/test_t20_backend_qa.py`，补测试模块路径。T15 的 2,000 行预检沿用独立批次，T23 的两项外部模型/重放测试未运行。正式目标候选未上线。[受管进程独立报告](../../../finetuning/reports/qa/t20-owned-server-retest-a68171b.md)

### 2026-12-21 T20-QA-DUPKEY-001

本地推理 HTTP 返回体和内部 content 均拒绝任意层重复键、NaN、正负 Infinity 与浮点溢出。错误进入 validation_failed / needs_human_review，不自动调用付费服务。真实基座第 4 条重复 continuous_groups 被严格解码拒绝。未修改 DeepSeek 解析、历史分数或生产配置。DEV 11ae119，集成 a4aebc9，独立 test_local_provider.py 23 项通过。沙箱 TestClient 等待，切换到隔离环境运行后端全套，隔离与主仓各 169 项通过，均有一条 Starlette 弃用警告。
