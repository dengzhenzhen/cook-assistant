# T08 usage 真实性独立复测：DEV 480842a

- 日期：2026-11-18；固定修复 DEV `480842a`，QA cherry-pick `f6a9f5f`；前置 T08 修复 QA-001/002 已关闭。
- 结论：**T08-QA-003/P2 CLOSED**，Mock 工具局部 QA 通过；T08 真实 100 条配对、真人校准和教师选型仍 **NOT_RUN / BLOCKED**。

Mock 响应分别缺整个 usage、空 usage、只给 input 或 output、以及把 input token 数写成字符串时，均只发一次本地请求，不生成 candidate，labeled 阶段失败。前四类记录 `usage_missing`；非法数值类型记录 `invalid_response_shape`。审计行保留原答案供排错，`usage_json` 为 NULL，没有假造 0/0。正常响应的两个整数 token 数仍保存；附加的 provider 思考字段继续只取数值白名单，答案中的 `reasoning_content` 继续拒绝归档。

验证与 T09 复测同批执行：T08/T09 定向测试 **74 passed**；相关 Ruff 0.14.5 **All checks passed**（完整命令见 `t09-retest-62dec22.md`）。测试只用内存 `httpx.MockTransport` 与自编文本；真实服务缺失 usage 的频率和收费规则未实测。
