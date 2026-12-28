# T17 independent QA preparation

Read-only preparation against the original `gguf-quantization.md`, MAIN commits `4b0fc08` and `5768fb7`, and ignored base-model artifacts at `/root/cook-assistant/finetuning/artifacts/t17-base-engineering/`. DEV's unfinished T17 implementation was not inspected or tested. The four files are **untrained Qwen3-0.6B engineering artifacts**, not a selected T15/T16 candidate.

## Existing engineering evidence independently checked

| Stage | Bytes in report and file | SHA256 matches file | Recorded response parses as exact `{"ok": true}` |
| --- | ---: | --- | --- |
| F16 | 1,509,347,168 | yes | yes |
| Q8_0 | 804,753,248 | yes | yes |
| Q5_K_M | 551,377,760 | yes | yes |
| Q4_K_M | 484,219,744 | yes | **no**; response is Markdown fenced JSON |

For all four stages, the persisted `cpu-server-summary.json` exactly equals the corresponding committed report entry. The raw `cpu-server-response.json` content was parsed independently with `json.loads`; Q4_K_M fails without stripping the fence. The committed `batch_exit_code=1` is consistent with that failure. `prompt_sha256` matches the ignored `prompt-json.txt` bytes. All four raw responses record the same seed 7, temperature 0.7, top-k 20, top-p 0.8, maximum 32 tokens, empty grammar/stop list; the script uses CPU `llama-server` with zero GPU layers, four threads and context 512. This verifies saved file/report consistency, not a fresh generation run or model quality. No SHA mismatch was observed.

## Fixed-version acceptance matrix

| Gate | Independent checks on a committed T17 implementation | Failure / limitation |
| --- | --- | --- |
| Artifact identity | Trace T15 full pilot route, frozen T16 candidate, base revision, adapter weight/config SHA, tokenizer/template/special-token hashes and llama.cpp revision through merge, F16 GGUF and Q8/Q5/Q4 manifests; independently hash every existing file and compare declared byte size. | Missing trained adapter or frozen candidate must stop before merging or labeling a result as release eligible. Artifact paths, quantization parameters and license must be explicit; no hash-only self declaration. |
| Merge and conversion | Compare fixed paired cases before/after LoRA merge and before/after F16 GGUF conversion using the same requests, route, source policy, decoding and evaluator fingerprint. Record each stage's N, failures and metric deltas. | A final-only comparison, missing denominator, changed prompt/template, or omitted failed cases cannot pass. Avoid calling an untrained-base smoke a merge regression. |
| Quantization | Run same cases for F16, Q8, Q5 and Q4 with immutable inputs/config and per-stage hashes, size and latency/usage. If importance-matrix calibration is used, prove it references train split only, not validation/Gold/test. | Q4 engineering smoke already fails strict JSON; it must remain a failure unless a new fixed run genuinely passes. Do not silently strip Markdown fences or repair outputs in scoring. |
| Offline load and output | Each candidate must actually load with CPU-only llama-server and generate. Capture raw response, strict JSON parse, template-leakage and unexpected `<think>`/reasoning markers, generation settings, server exit and timing. | One JSON smoke does not establish cuisine semantics, source support or all route/mode slices. Missing model/server or timeout is NOT RUN/FAIL, never an inferred PASS. |
| Quality decision | Recompute per-stage quality gaps and pre-registered gates on genuine frozen T16 Gold; choose the smallest passing quantization or retain a higher-precision version/return to training. Include target CPU budget evidence separately. | Real T15 adapter, T16 frozen choice and human-reviewed Gold are still absent: quality and release decision remain BLOCKED regardless of engineering artifact readability. |

On receipt of DEV's complete fixed commit, tests should first exercise manifest/parser gates with self-authored small fixtures and failure injection, then use existing ignored artifacts for read-only SHA/format checks. No model generation, merge or real quality run is authorized by this preparation.
