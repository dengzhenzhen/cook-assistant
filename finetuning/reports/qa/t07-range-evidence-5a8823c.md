# T07 食材范围证据独立 QA

固定 DEV 提交 `5a8823ce9bfece52449909d6764ea80263159b9c`，QA 工作树取为 `fc62dec`。结论：**PASS（本次范围解析与两条路线证据契约）**，未发现新缺陷。

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q --tb=short finetuning/tests/qa/test_t07_range_evidence_qa.py finetuning/tests/test_output_contract.py finetuning/tests/qa/test_t07_output_contract.py` → **107 passed，0 failed，0 xfail**。Ruff 0.14.5 检查 T07 改动模块、DEV 测试及两份 QA 测试 → **All checks passed**。

独立 QA 用自编来源句和重新定位的原文证据，分别运行 direct 与 layered：`10ml–15ml`、`10毫升至15ml`、`10～15毫升`、`10ml–15毫升` 在完整同单位双端引用下均得到相同 Recipe，规范化范围为 10–15 ml。混合单位 `10ml–15g`、伪造上限 20、只引用 10 或 15 的截断端点、约数及“左右”、把“食用橄榄油”缩短为“橄榄油”冒认，均在两条路线被拒绝。原 T07 对资源、时长、分数/小数和名词证据的回归继续通过。

范围语义以现有 `parse_amount` 及证据验证能力为界；本轮不把任意同义食材名或自然语言近似区间推断为可明示的精确数量，也未调用模型或真实 API。MAIN 另行验证的真实橄榄油样例不计入本次离线通过数。
