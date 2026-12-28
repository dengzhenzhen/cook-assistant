# T16 offline four-arm matrix: independent QA

Fixed business sequence `b36f4c9` → `c0352c2` → `5dd14a5` → `7402108` → documentation `28662d9`; QA cherry-picks end at `eef6dbd`. Tests use only self-authored rows and explicitly simulated validation decisions. No Gold experiment, human source audit, fine-tuned adapter, RAG quality run, or target CPU measurement was performed.

## Consumer checks

- Four exact groups and both A/B routes are required. Per-case identity/order, mode, Gold reference, strata, challenge tags, rule fingerprint, adapter/index role, input policy and decoding configuration drift fail closed. A tampered JSONL hash is still checked by the T12/T14 snapshot loader.
- The fixed case denominator is retained in paired rows and summaries. In the two-case self-authored example, the missing second RAG latency and output usage remain `known=1, missing=1, N=2`; all-refusal ingredient F1 is `N/A`, not 100%.
- A validation report with incomplete source-support review remains `BLOCKED` and cannot freeze a candidate. For the isolated freeze interface, an explicitly simulated reviewed validation report can freeze one candidate. Distinct validation/final dataset hashes with matching configuration are accepted by the corrected implementation; reusing a dataset hash, overlapping case IDs, or changing prompt configuration is rejected. The original `b36f4c9` implementation was loaded read-only in an independent test and rejects the legitimate distinct-dataset case, reproducing the fixed binding bug.
- Final-stage comparison checks the frozen Gold's case IDs, reference labels, request mode and slices even if all four report arms agree on a rewritten value. The CLI fails a missing group without creating an output file.
- `assess_final` leaves external quality/performance/sign-off gates blocked and emits no winner. The self-authored fixture cannot satisfy a real release decision.

## Scope and outstanding work

This is a **consumer-only tool pass**. The current T12/T14 evaluation producers do not emit `ablation_binding` (repository search found it only in the T16 consumer), so genuine four-arm reports with run-bound model/adapter/index/decoding/data provenance have not been produced by the normal entry points. The QA fixture adds bindings by hand solely to exercise the consumer. Real validation candidate selection, final Gold assessment, source-support review, 0.6B and 0.8B comparisons, T01 thresholds, and CPU results remain **NOT RUN / BLOCKED**. The tests do not claim a quality winner.

`PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/qa/test_t16_ablation.py finetuning/tests/test_ablation.py` → **11 passed**. Cached Ruff **0.17.1** on the independent QA test and `git diff --check` → passed.
