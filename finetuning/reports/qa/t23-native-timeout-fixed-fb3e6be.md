# T23 native timeout fixed-version independent QA

Fixed DEV commit `fb3e6be`, QA cherry-pick `362d7b7`. **T23-NATIVE-QA-001 CLOSED for local tool behavior.** No frozen Gold, training, paid call, quality baseline, or target CPU release test was run.

The prior strict timeout xfail is now an ordinary assertion: an injected Toy model exceeding `BaselineConfig.timeout_seconds` returns `error=timeout` without answer content, and its next request succeeds. A separate Toy exercise forces the production fork path: the timed-out child is killed/reaped, a later 200,000-character pipe reply drains and returns, and no new child remains active. Removing `fork` from supported start methods raises before work. The comparison validator accepts only `timeout_policy=per_case_fork_kill`; a matching input hash with `toy_posix_timer` is refused. The unsupported injected timer environment is deliberately fail-closed.

Both pinned local models were then run with the committed engineering-only smoke script, sequentially and without Gold:

| Model | Fixed revision | Weight SHA-256 | Profile SHA-256 | Results | QA exit |
| --- | --- | --- | --- | --- | --- |
| Qwen3-0.6B | `c1899de289a04d12100db370d81485cdf75e47ca` | `f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b` | `8b5656f7f618fff9e9177fe93783415f3f4ad47c6039c1411ad2e387c3b3edbe` | 2 successful 2-token calls, forced timeout 75.587 ms, successful call after timeout; same prompt-token SHA on all successful calls | 0 |
| Qwen3.5-0.8B | `2fc06364715b967f1860aea9cf38778875588b17` | `04b1c301231dd422b8860db31311ab2721511346a32cb1e079c4c4e5f1fe4696` | `ff5420e40126c6594152abcbe5b6ffcd24126e373d34b91ac3859d671ecb6939` | 2 successful 2-token calls, forced timeout 73.703 ms, successful call after timeout; same prompt-token SHA on all successful calls | 0 |

Both QA output JSONs bind `runner_sha256=29c3456936343fda2b54254b1003dabbe845374de94063382dde417569170475`, identical to the fixed source and committed DEV smoke receipts, and record `timeout_policy=per_case_fork_kill`. Exact QA outputs and exit receipts are `/tmp/t23-qa-native-timeout-qwen3-0.6b.json`, `/tmp/t23-qa-native-timeout-qwen3.5-0.8b.json`, and matching `-exit.txt` files. Each script loaded and hash-checked the pinned local model/tokenizer/profile before the four calls. A 1 ms forced deadline yielded roughly 74–76 ms wall time because child start/kill/reap overhead is included; this is a bounded engineering failure, not a 1 ms hard real-time guarantee.

Validation: fixed FT environment with actual 0.6B tokenizer, `pytest -q finetuning/tests/qa/test_t23_native_input.py finetuning/tests/test_native_baseline.py finetuning/tests/qa/test_t23_comparison.py` → **18 passed**. Ruff 0.14.5 on touched QA test → passed. The 0.8B smoke used the separately locked Transformers 5.3 environment and fixed read-only weights. These 2-token smokes establish local process and generation wiring only; Gold quality, realistic timeout rate, CPU deployment latency, and final model selection remain **NOT RUN / BLOCKED**.
