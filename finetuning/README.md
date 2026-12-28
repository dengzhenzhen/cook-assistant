# Recipe text distillation

This directory holds the separate, text-only distillation project. T01 establishes the shared task envelope, example cases, measurement definitions and release blockers. Model extraction fields and conversion into `Recipe` are specified in T07. Later sections document source collection, model compatibility smokes and offline data tools. These checks do not establish trained-model quality or replace human review. OCR remains outside this project.

## Layout

- `src/recipe_distillation/contract.py`: version `1.0` request, status and error-code envelope. A successful final result contains the existing `service.schemas.Recipe` model.
- `examples/t01_cases.jsonl`: five input classes and expected outcomes; illustrative fixtures, not measured model results.
- `METRICS.md`: fixed metrics, denominators and proposed quality gates.
- `BUDGET.md`: target machine and performance budget register; unknowns block release acceptance.
- `tests/`: contract and example tests.

Use Python 3.10+ and the separate pinned environment installed with `uv sync --project finetuning --locked` (see T02 below). From the repository root, run the full finetuning suite with:

```sh
PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python -m pytest -q finetuning/tests
```

Backend tests use the existing root environment: `PYTHONPATH=backend .venv/bin/python -m pytest -q backend/tests`. The finetuning suite needs Transformers for its real tokenizer checks; the two environments keep their own dependencies. QA tokenizer checks default to this checkout's `finetuning/models/qwen3-0.6b`. Set `COOK_DISTILL_TOKENIZER_DIR` when reusing the same pinned tokenizer from another local directory. Missing model resources are reported as skipped, which does not establish tokenizer or training acceptance.

On success, `program_default_fields` is computed from fields omitted in the supplied `Recipe` and its nested models (for example `recipe.servings` or `recipe.tasks[0].resources`). Its values remain present for compatibility, but consumers must treat them as program defaults, not source facts. `estimated_fields` is the existing `Recipe` marker for deliberately estimated values; extraction evidence and source spans will be specified in T07. `source_type: image` exists in the legacy `Recipe` schema but is outside this task's supported modes.

## T02 experimental environment

`pyproject.toml` and `uv.lock` pin the separate training environment, including OR-Tools for the existing backend scheduler import, sentencepiece for GGUF conversion and Ruff for linting. The model, tokenizer and template revisions are in `environment.json`; source verification and actual smoke status are in `reports/t02.md`. These experiments use local artifacts under ignored directories.

```sh
UV_CACHE_DIR=finetuning/cache/uv uv sync --project finetuning --locked
PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python -m pytest -q finetuning/tests
finetuning/.venv/bin/ruff check finetuning/src finetuning/scripts finetuning/tests
HF_HOME=finetuning/cache/hf finetuning/.venv/bin/python finetuning/scripts/smoke_model.py --model-dir finetuning/models/qwen3-0.6b --local-files-only --output finetuning/artifacts/t02-dev-rerun
python3 finetuning/scripts/smoke_cpu_server.py --server finetuning/cache/llama.cpp/build-cpu/bin/llama-server --model finetuning/artifacts/t02-smoke/qwen3-0.6b-f16.gguf --prompt finetuning/artifacts/t02-dev-rerun/prompt.txt --output finetuning/artifacts/t02-dev-rerun
```

The local model option reuses pinned 0.6B weights and verifies their hash; without it, the script downloads that pinned revision. The CPU command requires the pinned llama.cpp build and converted GGUF, with preparation commands in `reports/t02.md`; local sockets may need sandbox escalation. A failed JSON response or dependency/load failure is a failed compatibility check, not a reason to advance to large-scale training.

## T03 source ledger and snapshots

`src/recipe_distillation/data_store.py` keeps versioned source text, source family, URL, UTC fetch time, license basis, pipeline mode/version and per-layer task status in SQLite. The layers are `raw → clean → labeled → reviewed → splits`. A task's raw layer is created from a stored full source; it cannot be a name-only training record. Later layers can be claimed, completed, failed and retried, with attempts counted. After an exclusive process restart, `recover_running()` marks abandoned running stages as failed so a bounded retry can claim them. Run this recovery only when no worker is active.

Snapshots contain one deterministic JSONL file for each layer and a manifest with per-layer counts, total count, SHA256, schema version, parent version and configuration. Every exported record includes source text and source metadata so labels and review decisions can be traced back. Existing snapshot versions cannot be overwritten through the exporter. Secrets and credential-like values are rejected before storage/export; explicit token usage counters such as `token_count` are permitted. The local SQLite database belongs under ignored `finetuning/data/` or `finetuning/cache/`; generated training data and weights are ignored by Git.

`examples/t03_synthetic/sample-v1/` is a **self-authored format fixture**. Its review and split labels are synthetic demonstrations, not a real audited gold set, and its manifest says `training_eligible: false`. Do not train or evaluate from it.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_data_store.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_snapshot.py finetuning/examples/t03_synthetic/sample-v1
```

## T07 output routes

`OUTPUT_CONTRACT.md` defines the direct `Recipe` and shorter layered extraction routes, evidence spans, unknown/estimated semantics and deterministic conversion. Versioned JSON Schemas and a paired self-authored example are under `schemas/` and `examples/`. The local conversion check is:

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_output_contract.py
```

## T04 search-name catalog

`catalog/seeds.csv` has 532 curated search targets, with aliases, ingredients, method, region/version, target equipment and challenge tags. The reviewable inputs are `catalog/seeds_source.txt` and `catalog/name_metadata.json`. `catalog/coverage.json` and `catalog/COVERAGE.md` show counts, sparse strata and the next collection targets. These are search seeds only. T05 separately includes 60 real, unreviewed public-license source candidates; valid training samples still count as zero.

```sh
python3 finetuning/scripts/build_name_catalog.py --check
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_name_catalog.py
```

## T05 source collection

`src/recipe_distillation/collection.py` uses DeepSeek Search content when it passes the full-body check, otherwise Fetch. Search snippets and summaries are never accepted as page text. It records each request attempt, estimated billable cost, source outcome and retry status in the same SQLite database as T03. HTTP transport can be replaced with `httpx.MockTransport` for deterministic tests. Mock outputs are marked `SIMULATED` and are not stored as source originals. No API calls happen during import.

For independently obtained licensed originals, provide JSONL with `url`, UTC `fetched_at`, SHA-256 of the exact UTF-8 `raw_text` as `content_hash`, `license_basis`, and `raw_text`. Optional `source_id` and `family_id` are preserved; otherwise both derive from a normalized URL. `provenance/t05_public_candidates/` records the pinned HowToCook commit, Unlicense declaration, per-source URL and hashes, and `training_eligible: false`. The 60 complete originals are an ignored local artifact under `data/public-candidates/howtocook-58c1b9af7900a9489c340bca39ef94a9a62314b1.jsonl`; they are not committed. All 60 come from one repository, so this batch does not establish 2–3 independent sources per dish:

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/collect_sources.py --database finetuning/data/sources.sqlite import finetuning/data/public-candidates/howtocook-58c1b9af7900a9489c340bca39ef94a9a62314b1.jsonl
```

The extended public pool contains **351** sources including those original 60, all from the same repository. Its retained body bundle is `data/public-pool/howtocook-58c1b9a-v1/sources.jsonl`; metadata and license are in `provenance/t05_howtocook_pool/`. A separate 351-source clean/snapshot receipt is in `provenance/t06_howtocook_pool/`. It has zero human calibration decisions and no teacher labels or gold status; the original 60-source calibration cohort is unchanged.

The optional paid command is disabled by default. It requires an explicit `--allow-paid`, positive `--max-calls` and `--max-cost-usd`, a license basis, and the `COOK_DEEPSEEK_API_KEY` environment variable. No `.env` file or key file is read. This command has not been run with a live API:

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/collect_sources.py --database finetuning/data/sources.sqlite deepseek --seed-id ID --dish-name NAME --license-basis LICENSE --allow-paid --max-calls 3 --max-cost-usd 0.003
```

## T06 clean and cluster candidates

`src/recipe_distillation/cleaning.py` removes only a known boilerplate footer and standalone image links from recipe Markdown. It keeps ingredient, quantity, time and ordered step text. Mixed or incomplete recipes enter `quarantine.jsonl` and fail the T03 clean stage; only successful clean records appear in `clean.jsonl`. Exact normalized hashes and character 3-gram Jaccard similarity form deterministic connected-component families. T06 writes the effective `family_id` in its clean/cluster artifacts without altering the original T03 source provenance. Downstream splitting must use the T06 family mapping, and clusters with `cross_chain_review_needed` require human review.

The provisional similarity threshold is `0.88`; it has not been calibrated by people. `review_pairs.jsonl` contains 100 real source pairs with empty human labels. The ignored bundle and T03 snapshot are versioned and cannot overwrite an existing version. The tracked `provenance/t06_howtocook/manifest.json` contains only counts and hashes. Nothing in this stage creates a teacher label or training eligible sample.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/clean_sources.py --database finetuning/data/sources.sqlite --output-root finetuning/data/t06 --version RUN_VERSION --snapshot-root finetuning/data/t06-snapshots
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/verify_snapshot.py finetuning/data/t06-snapshots/RUN_VERSION
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_cleaning.py
```

## T08 teacher candidates

`src/recipe_distillation/teacher.py` supports DeepSeek Flash JSON mode and a loopback OpenAI-compatible local endpoint. Configurations are versioned under `configs/t08*.json`; the system prompt is `prompts/t08-system-v1.txt`. Both raw and cleaned full text go to the teacher as untrusted user data. Evidence spans must resolve against the raw text. Every HTTP attempt records the configured and response model, prompt version and hash, sampling, usage, latency, estimated API cost, answer or error. The separate candidate envelope remains `pending_t09_t10_review` and `training_eligible: false`; it is neither a gold label nor an approved training sample. The adapter does not persist `reasoning_content` and rejects answer text containing `<think>` markers.

Responses missing either provider input or output token usage are recorded with `usage_missing` and cannot produce a candidate. A zero count is accepted only when the provider explicitly returns numeric zero. The pipeline does not ask the model to invent billing metadata during JSON repair.

`scripts/teacher_candidate.py` starts with zero calls and zero USD budget. `--mock-answer-file` accepts a self-authored T07 pair fixture whose `source_text` exactly matches a self-authored source in a T03 database with a successful T06 clean stage; output is marked `SIMULATED`. A live run additionally needs an explicit paid budget, a T06 human calibration manifest with at least 100 reviewed pairs, and `COOK_DEEPSEEK_API_KEY` in the environment for DeepSeek. The 124-pair T06 calibration is signed at 0.863309 and passes the live proof verifier. The paired experiment still requires a running local teacher. Do not load credentials from files. Local API billing may be zero while hardware, energy, and operating costs remain unmeasured; this adapter reports API cost only. The declared local 27B revision and chat template have not been run or verified here.

The live calibration proof is a JSON file with `format_version: "t06-human-calibration-1"`, relative paths `t06_manifest_path`, `t06_provenance_path`, `review_pairs_path`, `clean_file_path`, `decisions_file_path`, the original `t06_manifest_sha256`, and `clean_version`. The provenance path must resolve inside the tracked `finetuning/provenance/` directory. The decision JSONL must contain at least 100 distinct pairs from the original T06 queue, each with `left`, `right`, their source IDs and versions, `human_label` (`same` or `different`), `human_reviewed: true`, nonempty `reviewer_id`, and timezone-aware `reviewed_at`. `calibration` must state the chosen `threshold`, exact decision file `decision_sha256`, recomputed `reviewed_pair_count`, `false_merge_count`, `missed_merge_count`, `reviewer_ids`, plus `signed_off_by`, `signed_off_at`, and `signoff_statement`. The code checks these against the original queue, tracked provenance, clean file hashes, and source database; it cannot authenticate whether a named person actually reviewed the pairs. The verified local proof is at `finetuning/data/t06-calibration/howtocook-history-124-unsigned-v2/signed-proof.json`.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_teacher.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/teacher_candidate.py --database finetuning/data/self-authored.sqlite --config finetuning/configs/t08-deepseek-flash.json --source-id SELF_AUTHORED_ID --mock-answer-file finetuning/examples/t07_pair.json --max-calls 1
```

The example CLI command requires a prepared self-authored database and a route that matches the fixture. It does not contact the provider. It is not a 100-source paired trial.

## T09 semantic validation

`src/recipe_distillation/semantic_validation.py` revalidates T08 candidate envelopes through the T07 A/B contracts, then applies conservative checks for negated quantities or equipment, operation-specific durations, dependency direction, and continuous-group operation evidence. T07 and the existing scheduler reject missing references, cycles after continuous-group prerequisite promotion, invalid resources, and task/hold double counting. Ambiguous dependency wording becomes `review_required`; a valid rule result still goes to human review and never sets `training_eligible`. Kitchen capacity failure is recorded separately as feasibility, not a false recipe error.

The versioned queue command reads T08 labeled stages and writes `decisions.jsonl`, `quarantine.jsonl`, and `report.json`. These contain stable issue codes, field paths and cited spans. It does not update T03 review stages. The report counts the processed candidates and leaves false rejections `NOT_MEASURED_REQUIRES_HUMAN_REVIEW`; fixture counts are not teacher quality estimates.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_semantic_validation.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/validate_candidates.py --database finetuning/data/CANDIDATES.sqlite --output-root finetuning/data/t09 --version RUN_VERSION
```

## T10 external reviews and gold freeze

`REVIEW_GUIDELINES.md` defines reviewer decisions, field corrections, metric labels, independent review, disagreement arbitration and train/RAG exclusion. `src/recipe_distillation/gold_review.py` audits externally supplied `t10-1.0` review JSONL against T01 request/result classes, T03 sources, a hash-checked T06 clean artifact, and T07/T09 canonical output for successful recipes. Successful recipes additionally need a LIVE T08 candidate; T01 name-only, missing information, non-recipe and mixed-recipe cases retain a reviewed non-success status without inventing a Recipe. `scripts/review_gold.py audit` reports each input's gaps and freeze thresholds without making an approval. The explicit `freeze` command refuses any simulated/self-authored candidate, fewer than 300 accepted records, missing strata, fewer than 20% double independent reviews, or unresolved critical conflicts. A successful new version includes a gold manifest and source/family or request-hash exclusion list; existing versions cannot be overwritten. No real reviews or gold samples have been created.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_gold_review.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/review_gold.py --database finetuning/data/CANDIDATES.sqlite --t06-manifest finetuning/data/t06/T06_VERSION/manifest.json --clean-file finetuning/data/t06/T06_VERSION/clean.jsonl --records finetuning/data/reviews/EXTERNAL_RECORDS.jsonl audit
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/review_gold.py --database finetuning/data/CANDIDATES.sqlite --t06-manifest finetuning/data/t06/T06_VERSION/manifest.json --clean-file finetuning/data/t06/T06_VERSION/clean.jsonl --records finetuning/data/reviews/EXTERNAL_RECORDS.jsonl freeze --output-root finetuning/data/gold --version GOLD_VERSION
```

## T11 split and training pack

`prompts/t11-system-v2.txt` and `src/recipe_distillation/training_protocol.py` define the shared `t11-response-1.1` answer union: successful extraction keeps its reviewed T07 direct/layered JSON; incomplete, name-only, non-recipe and mixed inputs use the corresponding non-success T01 `TaskResult` JSON with `recipe: null`. The actual message includes the selected route's deterministic T07 schema and a T01 non-success-only schema; their hash enters the pack manifest and token length. The old v1 prompt remains for historical records. The system prompt treats `source_text` as untrusted. T12/T14 can reuse `messages()`, `expected_answer()` and `validate_answer()`.

`src/recipe_distillation/split_pack.py` requires a hash-valid frozen T10 Gold set, T06 human calibration proof and individually valid external T10 training reviews. It excludes Gold source IDs, T06 families, exact input hashes and near duplicates before publishing. Families are assigned to train/validation/test/challenge with a fixed seed before optional trailing-newline copy-format augmentation. The 2,000 training floor counts **distinct final validated train inputs** after normalization; original and augmented counts are reported separately. An augmentation that only repeats the normalized source, such as the current trailing-newline fixture, cannot increase that floor. The target category proportions are normal 50%, noisy 20%, complex 15%, missing 10%, retrieval negative 5%, with at most five percentage points deviation. The challenge gate checks unseen dish names against normalized aliases from the pinned catalog and unseen sources by domain or repository, so two HowToCook paths do not count as separate sources.

The pack uses the pinned local Qwen3-0.6B tokenizer and non-thinking chat template from T02 with `local_files_only=True`. It reports actual prompt, answer and full chat token lengths. Overlength examples go to `oversize.jsonl` with complete answers; no target is truncated. A successful immutable version writes explicit split IDs, category and length distributions, independent source and augmentation counts, input hashes, and `rag_exclusion.jsonl` for later RAG indexing. T11 writes no RAG examples; the future index must apply this exclusion file and rerun near-duplicate checks against Gold. No real Gold or T06 calibration exists yet, so the production pack is blocked and no training-eligible dataset has been created.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_split_pack.py
PYTHONPATH=backend:finetuning/src finetuning/.venv/bin/python finetuning/scripts/pack_training.py --database finetuning/data/CANDIDATES.sqlite --t06-manifest finetuning/data/t06/T06_VERSION/manifest.json --clean-file finetuning/data/t06/T06_VERSION/clean.jsonl --reviews finetuning/data/reviews/EXTERNAL_TRAIN_REVIEWS.jsonl --gold-dir finetuning/data/gold/GOLD_VERSION --calibration-proof finetuning/data/t06/HUMAN_PROOF.json --tokenizer-dir finetuning/models/qwen3-0.6b --output-root finetuning/data/t11 --version PACK_VERSION
```

## T12 offline evaluation and paired local baseline

`src/recipe_distillation/evaluation.py` computes T01 `METRICS.md` raw and final measurements with fixed `N`, eligible `E`, accepted `A`, and fallback `F` populations. Refusals, malformed output and timeouts stay in `N`; eligible refusals contribute ingredient and critical-edge false negatives. A timeout or invalid answer becomes an explicit harness-generated T01 failure result in the final layer, while the raw layer retains the primary failure. A structurally valid raw T07 extraction retains field scores even if later evidence conversion fails; final scores still count the failed Recipe as absent. Repeated same-named tasks use source evidence anchors for dependency identity, with ambiguous claims conservatively counted as missed. Missing provider token usage remains unknown and is reported as missing coverage. Zero denominators are `N/A`, with counts and Wilson intervals. Normalization uses exact NFKC ingredient names, decimal g/kg and ml/l equivalence, and seconds for duration. Unsupported additions are a **Gold-assertion mismatch proxy**, not a substitute for source-based human review. Accepted semantic correctness and release signoff remain human tasks.

The `evaluate_baseline.py` command requires a frozen T10 Gold version of 300–500 records, valid paired Gold/exclusion hashes, complete T10 final labels and T03 source text before calling a loopback OpenAI-compatible service. Its `request_only_base` policy passes only the T01 request body for `extract_text`; a `retrieve_by_name` request has `source_text: null` until a real retriever supplies evidence. Gold source text stays in the scorer and is omitted from saved per-sample rows. Supplying a source through `paired_evaluate` is labeled `given_source_diagnostic` and is outside the ordinary base comparison. The command sends the same pinned model and decoding configuration to T07 direct and layered routes, preserves each source-bound Gold case separately, and writes raw responses, terminal results, usage, latency, errors, per-route reports and paired case IDs under a new immutable version directory. A response containing thinking markers is redacted to a SHA-256 plus error instead of archiving private reasoning. It does not retry, repair JSON, fetch models or call a paid provider. The configured model revision is a declared pin; the loopback server must be provisioned and independently checked against it before a real run. The current real Gold count is **0**, so no real baseline exists and the command is blocked before inference.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_evaluation.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/evaluate_baseline.py --database finetuning/data/CANDIDATES.sqlite --gold-dir finetuning/data/gold/GOLD_VERSION --config finetuning/configs/t12-baseline-v1.json --output-root finetuning/data/t12 --version BASELINE_VERSION
```

`source_support.py` provides the separate, source-grounded unsupported-addition measure required for release review. The baseline's Gold-assertion mismatch remains a diagnostic proxy. The audit derives every factual ingredient, quantity, unit, operation time, temperature, equipment and dependency assertion from the current raw/final prediction, excluding generated IDs and marked program defaults. External records must bind the evaluation manifest and Gold version, source-bound case, configuration/route/layer, response bytes, parsed and converted values, actual model-input text, and source references. A `supported` decision needs an exact span and basic ingredient/operation ownership check; an authorized estimate needs its marker and reviewer authorization. Unknown, missing, duplicate, stale or simulated records leave the actual rate `N/A`. The code can validate declarations and provenance but cannot authenticate human identity. No such real external records exist yet.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/audit_source_support.py --evaluation-dir finetuning/data/t12/BASELINE_VERSION --export-queue finetuning/data/reviews/SOURCE_SUPPORT_QUEUE.jsonl
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/audit_source_support.py --evaluation-dir finetuning/data/t12/BASELINE_VERSION --reviews finetuning/data/reviews/EXTERNAL_SOURCE_SUPPORT.jsonl --require-complete --output-report finetuning/data/reports/SOURCE_SUPPORT_VERSION.json
```

## T13 reviewed local recipe index

`src/recipe_distillation/rag_index.py` builds a versioned JSONL snapshot from individually approved T10 reviews whose Recipe still passes T07/T09 through the review audit. It uses a deterministic longest-match Chinese dictionary tokenizer with character fallback and BM25; the dictionary comes from reviewed dish names, ingredients, equipment and the pinned name catalog, so no external segmenter or model is downloaded. Exact dish name and catalog alias matches rank before BM25; multiple exact recipes remain visible for disambiguation. Candidates carry reviewed Recipe data plus raw source ID/version/hash and exact snippet offsets. At most three candidates and 1,600 snippet characters are returned by default. This is a character budget; T14 must still enforce a tokenizer budget before model inference.

An `experiment` index requires the verified frozen Gold manifest and exclusion list, removes Gold source versions, families, hashes and near-duplicate bodies, and requires at least 100 externally annotated unique queries spanning aliases, same names and no-result cases. A `runtime` index is explicitly marked `runtime_only` and cannot be used as the experimental answer base. Every new version re-audits reviews, rebuilds from the current source snapshot, hashes its documents, and refuses overwrites. Rebuild after deletion or source version update to avoid stale results. Reviewer declarations are externally supplied; the code checks their structure but cannot authenticate a person. Current real approved reviews and Gold are **0**, so no qualified index or real Recall@3 exists.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_rag_index.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/rag_index.py build --database finetuning/data/CANDIDATES.sqlite --t06-manifest finetuning/data/t06/T06_VERSION/manifest.json --clean-file finetuning/data/t06/T06_VERSION/clean.jsonl --reviews finetuning/data/reviews/EXTERNAL_RECORDS.jsonl --gold-dir finetuning/data/gold/GOLD_VERSION --query-annotations finetuning/data/retrieval/EXTERNAL_QUERIES.jsonl --output-root finetuning/data/t13 --version INDEX_VERSION
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/rag_index.py query --index-dir finetuning/data/t13/INDEX_VERSION --text 西红柿炒鸡蛋
```

## T14 RAG routing and paired evaluation

`rag_routing.py` keeps an `extract_text` request's own text as the only factual recipe source. It adds at most three terminology references from the reviewed index, limited to words already present in that text, with source IDs, version, role and span. For `retrieve_by_name`, only an exact reviewed dish name or catalog alias supplies the complete source body and direct-read reviewed Recipe; multiple exact versions require an explicit source ID/version choice, while no exact result returns T01 `source_not_found`. The `t14-context-v1` prompt labels retrieval context as untrusted and forbids copying conflicting ingredients, quantities or times into a full-text extraction. Online search is disabled by default; enabling its flag without a configured adapter still makes no network call. The fixed tokenizer measures full input messages, retrieval latency and prompt-token delta; overlength source text is refused rather than truncated.

`evaluate_rag.py` first verifies the frozen T10 Gold and matching Gold-excluded T13 experiment index with 100 external query annotations, then pairs base and RAG for both direct and layered routes with one model/decoding config and the same source-bound Gold case IDs. Gold source text is used only for scoring. A route refusal remains in the denominator without calling the model; successful retrieval records the actual primary source even when optional reference snippets are removed by the character budget. The local model client disables environment proxies and redirects. Reports include overall and mode/input-class latency and token counts with observed/missing samples and p50/p95; self-authored timing is not a real performance baseline. Real Gold and approved KB are still **0**, so no actual base+RAG quality or latency comparison has run.

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_rag_routing.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/evaluate_rag.py --database finetuning/data/CANDIDATES.sqlite --gold-dir finetuning/data/gold/GOLD_VERSION --index-dir finetuning/data/t13/INDEX_VERSION --tokenizer-dir finetuning/models/qwen3-0.6b --output-root finetuning/data/t14 --version EVAL_VERSION
```

## App 真实小样本试跑（2026-12-17）

本地试跑包 `finetuning/data/app-smoke-v1.zip` 包含 8 条训练、4 条验证和 2 条备用对话。解压后须能直接读取 `finetuning/data/app-smoke-v1/train.jsonl`。文件含来源正文，仅留在本地，Git 不跟踪。首次试跑使用已固定的 Qwen3-0.6B、CUDA、FP16 和 rank 16。保留真实 DeepSeek 的 App 请求及规范化答案。训练只监督答案和 EOS，验证生成只提供 system 和 user。

在仓库根目录执行，输出目录必须不存在。每次重跑使用不同目录。运行前检查数据清单和文件哈希。

```bash
export PYTHONPATH=backend:finetuning/src
export OMP_NUM_THREADS=2
DATA=finetuning/data/app-smoke-v1
RUN=finetuning/artifacts/app-smoke-replay-01
finetuning/.venv/bin/python - "$DATA" <<'PY'
import hashlib, json, sys
from pathlib import Path
root = Path(sys.argv[1])
manifest = json.loads((root / "manifest.json").read_bytes())
for name, expected in manifest["files"].items():
    content = (root / name).read_bytes()
    if len(content.splitlines()) != expected["count"] or hashlib.sha256(content).hexdigest() != expected["sha256"]:
        raise SystemExit(f"数据校验失败 {name}")
PY
finetuning/.venv/bin/python finetuning/scripts/run_app_smoke.py --data "$DATA" --output "$RUN" --steps 1
```

每步依次读取 8 个样本，累积梯度后更新一次。输出 `metrics.json`、`adapter/` 和 `predictions.jsonl`。验证损失按四条样本取平均，生成上限为 2048 个新 token 且总长不超过 4096。该脚本只用于验证本机训练、保存及重载。不含正式训练的断点续训、自动预算停机或数据准入机制。请勿把试跑数据用作冻结金标准，或将试跑适配器接入生产服务。

待 metrics.json 的 status 为 completed 后运行下列命令。评测直接使用原始生成文本，既不修复 JSON，也不向学生模型提供参考答案。

```bash
finetuning/.venv/bin/python finetuning/scripts/score_app_smoke.py --data "$DATA" --output "$RUN" > "$RUN/score.json"
```

`passed.student` 与 `passed.teacher` 分别统计四条输出中的 JSON 可解析数、App 结构与依赖校验通过数、菜名匹配数、默认厨房可排程数。默认厨房缺蒸锅等设备时合法菜谱也可能无法排程。这些检查无法判定食材、火候和操作是否正确。

对照包 `finetuning/data/app-smoke-v2.zip` 保持相同的菜谱和集合，只调整 assistant JSON 顶层字段顺序，先给出菜名、人数、食材和任务，再列占用与连续组。按实际分词结果更新长度。以下命令重跑 8 步的字段顺序对照。批量模式在内存合并适配器，左填充后一次生成 4 条，最长前缀决定可用生成长度。与默认逐条模式比较时须考虑 FP16 合并带来的数值差异。

```bash
export PYTHONPATH=backend:finetuning/src OMP_NUM_THREADS=2
for version in v1 v2; do
    DATA="finetuning/data/app-smoke-$version"
    RUN="finetuning/artifacts/app-smoke-$version-replay-step8"
    finetuning/.venv/bin/python finetuning/scripts/run_app_smoke.py --data "$DATA" --output "$RUN" --steps 8 --batch-generate || break
    finetuning/.venv/bin/python finetuning/scripts/score_app_smoke.py --data "$DATA" --output "$RUN" > "$RUN/score.json" || break
done
```
