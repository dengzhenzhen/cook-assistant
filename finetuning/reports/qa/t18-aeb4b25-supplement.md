# T18 target evidence-chain supplement

Fixed DEV supplement `aeb4b25191edcc7d27d93cb301f6036586bcb78d`, integrated in the independent QA worktree as `6a526c7`. It follows the first-pass executor report `t18-executor-66422e0-initial.md`; that report's three executor defects and concurrency/cold-wave evidence limits remain open.

The previous `66422e0` target gate recomputed only the last T17 comparison adjacent to the chosen quantization. The supplement requires a hash-bound sequence of all prior quantization reports: Q8 needs F16→Q8, Q5 additionally Q8→Q5, and Q4 additionally Q5→Q4. Each report is reloaded from its declared stage snapshots, compared to the saved content, and bound to the same export directory and route. The final report path must match `t17_quality_report`; the stage report SHA map is persisted in target gate evidence.

Independent self-authored Q4 negative probe supplies only the last Q5→Q4 declaration, with a frozen-format budget and matching toy host/model metadata. `_target_gate()` rejects it with `every T17 stage report` before attempting any quality report load. DEV's separate Q5 predecessor test also passes. No positive path with genuine T17 reports exists because trained candidate/Gold/source audits are absent.

Targeted command covering the updated executor, measurement and RAG tests: **22 passed, 4 strict xfailed**. Locked Ruff 0.14.5 on the changed T18 source and test files: **passed**. The xfails are low-level whole-request deadline semantics and the three executor defects documented in the initial report. Target CPU acceptance remains **BLOCKED / NOT RUN**; this supplement improves the software quality-evidence gate only.
