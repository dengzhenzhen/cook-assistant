# T12 名称检索输入边界补充：固定 e56eafe

- 日期：2026-11-19；针对 T12-QA-004/P1。原模型基础组的 `retrieve_by_name` 请求不应自动收到 Gold 完整来源正文；否则这是已给来源诊断，不能与后续无 RAG/RAG 四组公平比较。
- 自编 T10 格式 fixture 构造 source-backed `retrieve_by_name("番茄炒蛋")`，只模拟尚不存在的 300 条真人 Gold 门槛；真实 `run_baseline()` 从 SQLite `_record_text()` 取 Gold 原文，再经 `paired_evaluate/evaluate_one/messages()` 送本地 runner。捕获 direct/layered 请求均含非空完整 `source_text`，尽管用户请求只有菜名。`--runxfail` 明确在 `source_text is None` 断言失败；该行为没有在基线配置/manifest 标作 `oracle_source`。
- 预期：无 RAG 菜名组仅得到原用户请求；若单列 given-source 诊断，必须在配置、逐样本和报告中标明输入策略，并不把它当普通 name-only 端到端基线。全文 `extract_text` 模式仍应得到用户传入的原文，Gold raw 用于评分真值。
- QA 严格 xfail；不调用真实 HTTP/模型。真实 Gold 0、原模型 A/B 基线 0，此反例只证明工具请求组装边界。T12-QA-001～003 仍见初验报告，待固定修复复测。
