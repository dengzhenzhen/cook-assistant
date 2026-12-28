# T01 measurement contract — version 1.0

Freeze this document, the evaluation set and the target machine budget **before** first training. A change requires a version bump, a reason in T01, and a new comparison baseline. Plan section 7 values below are proposed gates, not observed results. The evaluator (T12) must emit numerators, denominators, excluded/undefined counts, dataset version, mode and input class for every rate. Empty denominators yield `N/A`, never 100% or 0%.

## Populations and counting rules

- **All requests `N`**: every distinct evaluation request submitted once to a specified system configuration, including timeouts, malformed JSON, refusals and retrieval failures. Retries are attached to the same request; final status is the first terminal response within the fixed timeout. A/B configurations use exactly the same request IDs.
- **Accepted requests `A`**: requests whose *final* result is `success`, contains a `Recipe`, and passes full schema and deterministic graph/resource validation. `A ⊆ N`. Returning `needs_human_review` is not acceptance.
- **Fallback requests `F`**: requests routed to a larger model, human review or another non-primary solver, whether the fallback succeeds or fails. `F ⊆ N`; report fallback outcome separately. An ordinary retrieval step in `retrieve_by_name` is not fallback. A primary model failure followed by fallback still counts as a primary failure.
- **Eligible requests `E`**: gold review says sufficient text and an in-scope single recipe exist. Gold `insufficient` and `multiple_recipes` remain in `N` for refusal and coverage measurements. Report `E` by mode and input class. Never remove difficult requests after running the system.
- **Raw extraction `R`**: the primary model's first terminal extraction output before deterministic conversion or fallback. Its JSON and schema rates use `N` as denominator, so routing and timeout failures remain visible. Exact extraction schema is T07.
- **Final output `O`**: the terminal final result after conversion and any fallback; its JSON, schema and semantic rates also use `N` unless otherwise stated. Record primary and final results separately.

A field is **source-supported** only when its source span or cited full retrieved text supports the stated value. An explicitly marked estimate is not a source fact; if estimates are permitted, gold review determines whether the estimate was authorized. Legacy `Recipe` defaults must not be scored as source facts. The reviewer fixes the canonicalization dictionary, numeric tolerance, entity matching and dependency severity rubric before evaluation; T10/T12 version these rules. Report all metrics with 95% uncertainty intervals where sample counts permit, plus raw counts.

## Automatic rates

| Metric and layer | Formula and fixed denominator | Proposed gate |
| --- | --- | --- |
| Raw JSON parseability | `raw_parseable / N`; a syntactically valid JSON object from `R` counts, including semantically invalid content. | ≥99.5% proposed for model output |
| Final JSON parseability | `final_parseable / N`; serializable terminal response satisfying JSON syntax. | Report separately; no weaker gate than raw |
| Raw extraction schema validity | `raw_schema_valid / N`; T07 extraction schema, including status representation. | Report; T07 fixes schema |
| Full `Recipe` schema validity | `final_recipe_schema_valid / N` and `final_recipe_schema_valid / E`; only an actual valid `Recipe` counts. Refusals are 0 in the first rate; the second shows eligible coverage. Also report `valid / attempted_recipe_outputs` as conditional diagnostic. | ≥99% proposed on attempted final `Recipe` outputs; all-request rates mandatory |
| Ingredient entity precision/recall/F1 | On `E`, micro-aggregate exact canonical ingredient matches: `P=TP/(TP+FP)`, `R=TP/(TP+FN)`, `F1=2TP/(2TP+FP+FN)`. Missing/refused outputs contribute all gold ingredients as FN. Report raw extraction and final `Recipe` separately. | F1 ≥95% |
| Explicit numeric normalization accuracy | `correct_supported_values / gold_explicit_values` across quantity, unit and time values after frozen unit normalization; missing and refused values count incorrect. Report the three components and combined micro rate, raw and final. Never score estimates as explicit. | Combined and each component ≥95% proposed; plan combined ≥95% |
| Unsupported added fields | `unsupported_asserted_fields / all_asserted_nonstructural_fields` on final accepted outputs; evaluate ingredient identities, quantities, times, temperatures, equipment and dependency claims. Structural IDs/defaults are excluded if labeled as program-generated. Report `unsupported_fields / N` and raw extraction companion. If no assertions, rate is `N/A`; manual audit is required. | ≤1% |
| Insufficient-information recognition | `correct_insufficient / gold_insufficient`; correct means `insufficient_information` with the gold-compatible code, and no fabricated recipe. Include name-only with no source and non-recipe text; report per class. | ≥95% |
| Automatic pass | `A / N` and `A / E`. | Target **BLOCKED** until before first training |
| Fallback rate | `F / N`, and `fallback_success / F`; label fallback type. | Target **BLOCKED** until before first training |
| Accepted coverage | `A / E`, plus `A / N` and counts per mode/challenge class. | Target **BLOCKED** until before first training |
| Conditional accepted correctness | `semantically_correct_accepted / A`; reviewer-defined exact or rubric assessment. Publish beside `A/N` to expose selective acceptance. | Target **BLOCKED** until T10/T12 rubric |

For precision or recall with a zero denominator, record `N/A` and constituent counts. For an empty gold ingredient list, do not award a perfect F1; score the case for refusal classification instead. For mixed-recipe input, gold expected status is `needs_human_review` unless the request explicitly selects a single recipe. All cases remain in `N`.

## Dependency and safety review

A **critical dependency** is a gold prerequisite whose omission can start an unsafe or invalid operation (for example, entering hot-pan work before required ingredients are ready). T10 reviewers freeze this label independently of model output. Measure `critical_missed_edges / gold_critical_edges`, with refused eligible requests counted as all gold edges missed for end-to-end coverage; also report `critical_missed_edges / gold_critical_edges_on_accepted_requests` and counts. Audit false added critical edges, DAG cycles, invalid references, resource double counting, holds and continuous-group claims separately. **Release gate: zero unresolved critical missed edges in the frozen challenge set plus explicit human sign-off.** This is an operational gate, not a claim that population risk is zero. No automated judge alone can approve it.

## Evaluation and release record

T12 records raw and final metrics for the four fixed configurations: base model, base + RAG, fine-tuned model, fine-tuned + RAG. Repeat semantic and constraint checks after each GGUF quantization (T17). T18 records cold start, first-token latency, total latency, peak memory, throughput and concurrent behavior on the target CPU with input/output token counts and thread count. T19 records cost as actual calls/tokens/compute plus estimates separately. A release cannot pass on aggregate metrics if a required mode or challenge class has no evaluated samples; T10/T12 freeze minimum class counts before scoring. T01's actual performance targets and automatic-pass target remain blocked in `BUDGET.md` until recorded before training.
