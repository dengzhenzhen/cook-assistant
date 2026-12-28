# T01 hardware and performance budget — version 1.0

Status: **BLOCKED for performance release acceptance**. No target machine, measured baseline or fixed service-level targets have been supplied. The plan's 20 token/s, 1,000-token, 50-second example and 2,000–8,000 training-token/s range are illustrative arithmetic only. They are not measurements or accepted targets.

| Item to freeze before first training | Current value | Evidence / owner |
| --- | --- | --- |
| Target CPU make/model, core count and ISA | BLOCKED — unknown | Deployment owner to identify exact host |
| Physical RAM, available RAM and OS | BLOCKED — unknown | Deployment owner |
| llama.cpp build/revision, quantization and thread count | BLOCKED — unknown | T02/T17/T18 |
| Intended concurrency and timeout | BLOCKED — unknown | Service owner |
| Input/output token budgets and context length | BLOCKED — unknown | T02/T12 length analysis |
| Cold-start, first-token, p50/p95 total latency ceilings | BLOCKED — unknown | Service owner to set before training |
| Peak resident-memory ceiling | BLOCKED — unknown | Deployment owner to set before training |
| Minimum automatic-pass rate and maximum fallback rate | BLOCKED — unknown | Product owner to set before training; equations in METRICS.md |
| Maximum training spend and pilot runtime | BLOCKED — unknown | T19 owner; no SFT run has been made |

T18 must populate actual target-machine measurements, sample counts and confidence intervals using the same frozen workload across candidate models. If any required value above is unknown, performance acceptance is **not run / blocked**, never passed by inference from parameter count or another machine. A development machine measurement may be logged for engineering but cannot substitute for target CPU evidence. The development host has an RTX 2080 Ti; T02 has now independently verified fixed 0.6B CUDA generation and untrained-adapter reload compatibility. This does not measure SFT throughput or production capacity, which remain unmeasured.
