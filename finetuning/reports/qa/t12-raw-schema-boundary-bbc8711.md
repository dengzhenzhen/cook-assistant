# T12 原始字段与 Schema 边界：固定 bbc8711

- T12-QA-005/P1 **OPEN**。`METRICS.md` 将 raw R 定义为确定性转换前首次输出，实体 F1 与显式数字分别报告 raw/final；整条 Schema 合法率另算。缺失/拒答输出的 Gold 实体计 FN，但已出现且可读的字段不应因另一必填字段缺失而全数作 FN。
- 自编 direct 原始 JSON 可解析，`recipe.ingredients` 中两项食材和明示 `2个` 均正确，只删除 T07 必需的顶层 `claims`。实际 `raw_schema_valid=false`、最终 Recipe 无效且两食材 FN=2（均合理）；但 raw 实体 TP=0、数量单位命中=0，预期保守抽取可读 raw 字段后分别为 TP=2、数量单位命中=1，同时保留 Schema 错误。`pytest --runxfail` 在 `raw TP == 2` 断言处得到实际 0。
- 独立 `finetuning/tests/qa/test_t12_evaluation.py::test_raw_parseable_missing_claims_still_scores_present_ingredient_fields` 保留严格 xfail。此结果不将 Schema 失败视为可接受 Recipe，也不计入真实质量；真人 Gold 与真实原模型输出均为 0。
- 额外来源支持率工具的验收矩阵见 `t12-source-support-preparation.md`，当前 Gold 差异代理仍不能当逐字段真人原文支持率。
