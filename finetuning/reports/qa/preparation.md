# 准备关卡独立 QA 方案

- QA 分支：`distill/qa`；准备基线：`5364f1376e526b1ee9a03b987c483071017a7866`。
- 范围：T01、T02、T03、T07，依赖顺序为 T01 → T02/T03 → T07（T07 依赖 T03）。
- 当前状态：仅完成验收设计；尚无指定 DEV commit，**未执行准备关卡验收**。本文的检查项均为待验证，不代表通过。
- 代码所有权：独立 QA 测试仅放 `finetuning/tests/qa/`，报告仅放 `finetuning/reports/qa/`；不修改生产代码或 DEV 工作区。

## 依据与现有测试入口

依据 `docs/RECIPE_DISTILLATION_PLAN.md` 及 `scope-contract.md`、`environment-lock.md`、`data-schema.md`、`output-contract.md`。现有 Python 测试使用 `pytest`，根 `pyproject.toml` 的默认 `testpaths` 仅指向 `backend/tests`，因此 QA 测试要显式指定路径。既有最终配方约束在 `backend/service/schemas.py` 的 `Recipe`、`backend/cook_scheduler/models.py` 的 `Request`，数量解析在 `backend/service/quantities.py`。新契约必须与这些边界相容；QA 不把文档中的目标值视为实测结果。

## 取版与留证

1. 等 MAIN 指定已完成的 DEV commit，记录完整 SHA、任务号、关联产物和文档版本；只检出或合并该指定版本，再从 QA 工作树测试。后续修复也按 MAIN 指定的新 SHA 重测。不得以 DEV 未提交工作区作为验收对象。
2. 每轮记录测试命令、起止时间、Python 与依赖版本、退出码、通过/失败/跳过数、日志路径和被测 commit。使用隔离的 `tmp_path` 与模拟响应，避免付费 API、真实凭证和大型模型下载。
3. 计划命令：`PYTHONPATH=/tmp/recipe-distillation-qa/backend:/tmp/recipe-distillation-qa /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa`；回归时再按受影响范围运行 `backend/tests`。命令以落地后的包布局为准，变动需在执行报告中写明。
4. 通过条件是对应任务的每项验收有可检查产物和实际结果；未执行项记 `NOT RUN`，缺外部资源记 `BLOCKED`，失败记 `FAIL`。不以代码存在或文档勾选代替验证。

## T01：边界与验收口径

- 核对契约版本、`extract_text`/`retrieve_by_name` 两种文字模式，以及成功、资料不足、需人工确认、失败状态和错误码；确认图片/OCR 没有进入本关卡承诺。
- 检查至少五组版本化输入和期望输出：完整正文、只有菜名、缺时长、非菜谱、多菜谱混排。重点验证缺失时长不伪装为原文明示值，只有菜名在无来源时不能编造配方。
- 逐项核对总计划的 JSON 可解析率、Schema 合法率、食材 F1、数量/单位/时间准确率、无依据字段比例、资料不足识别率、关键依赖漏边；每项须有计算公式、分母或明确人工审核办法。分别报告全请求、已接受请求、回退请求，原始抽取和最终 Recipe 两层指标；自动通过率与回退率不能省略。
- 检查训练前冻结的质量目标、延迟/内存/自动通过率预算及目标 CPU 信息；未确定硬件与预算时性能发布验收为阻塞，不能补填为通过。

## T02：模型与实验环境

- 审核 0.6B 主线与 0.8B 对照的独立配置，模型 revision、tokenizer、聊天模板、非思考模式、依赖锁、llama.cpp 转换/推理版本或哈希，以及 Python/CUDA/驱动/GPU/CPU 清单。检查清单和日志没有凭证。
- 对离线可执行部分做配置解析、版本一致性和轻量冒烟；若模型、adapter、转换工具和目标 CPU 实际可用，才执行短 JSON 生成、adapter 保存/重载、GGUF 转换和 CPU 生成，保存命令及退出状态。缺任一运行条件就逐项标 `BLOCKED`，不得声称兼容性通过。
- API 名称、Search/Fetch 能力及价格须有带日期的核实记录。QA 不发起付费请求；需要真实服务验证时由 MAIN 安排受控凭证和预算后另行测试。
- 已知 GPU 受操作系统环境阻断；真实 GPU 训练、adapter 训练/重载与其依赖的兼容性项保持未验证，不能由静态检查替代。

## T03：数据追溯与快照

- 用本地合成、无版权争议的菜谱文本测试 raw → clean → labeled → reviewed → splits 的记录链：`source_id`、`content_hash`、`family_id`、URL、抓取时间、许可依据、教师/提示词版本、字段证据、估计标记与审核记录可从任一训练条目追溯。
- 测试同一输入重复导入不会新建记录；原文变化产生新版本，已发布快照不被覆盖；失败与重试状态可查询、可断点继续。
- 固定输入和生成配置重复导出，比较 manifest 的记录数、文件哈希、`schema_version`、父版本及生成配置；验证训练样本包含原文和模式而非只有菜名。
- 用伪凭证哨兵扫描样例数据、manifest、日志，确认不泄漏凭证；测试异常路径不会把密钥写入产物。

## T07：输出与转换契约

- 校验 A 路线完整 `Recipe` 与 B 路线精简抽取的版本化 JSON Schema、字段映射表和同源配对示例。两路线转换结果都用现有 `Recipe.model_validate` 验证，并比较语义相同的最终字段。
- 对未知、缺失、原文明示、估计四种状态逐字段检查，尤其时间、用量、设备；证据引用必须指向输入片段，程序生成 UUID/默认值/单位换算要有清晰来源标记。
- 正反例覆盖依赖引用、环、资源映射与占用、hold 起止点、连续组顺序与外部备料依赖；不因原文相邻自动认定连续。必要时用现有 `Request` 校验 DAG 和资源约束。
- 分别检验完整正文与 only-name 资料不足示例，确保提示与输出状态一致，不从菜名凭空补全配方。

## 缺陷与报告格式

缺陷在本目录单独登记，至少包括：`BUG-ID`、任务、被测 commit、严重程度、最小复现（命令、输入、环境）、预期、实际、日志/产物链接、修复建议、状态和复测 commit。严重程度建议：P0 数据泄露/不可恢复破坏，P1 契约或追溯核心失败，P2 局部功能错误，P3 文档或可用性问题。每轮报告给出逐项 `PASS/FAIL/BLOCKED/NOT RUN`，并标明目标、估算与实测的区别。
