# T07 model output contract — version 1.0

This contract applies only to complete recipe **text** supplied by a user or retrieved from a full attributable source. A dish name alone remains a `retrieve_by_name` request under T01; without a complete source the expected result is `insufficient_information/source_not_found` (see `examples/t07_name_only.json`). No image, screenshot, OCR or prepared-dish photo is accepted. No model result is claimed by the synthetic examples.

## Two routes

| Route | Model emits | Deterministic post-processing |
| --- | --- | --- |
| A, direct | Existing `service.schemas.Recipe` plus one `FieldClaim` for each factual field | Verify claims against exact text spans, regenerate recipe/task UUIDs, revalidate `Recipe`/`Request`, reject double resource count |
| B, layered | `LayeredOutput`: ingredient names/raw amounts, local step IDs, explicit or estimated seconds, resource aliases, dependency refs, holds and continuous groups, each with evidence | Generate stable UUIDs, reuse `service.quantities.parse_amount`, map aliases to `DEFAULT_CAPACITIES`, build Recipe and validate graph/resources |

Both routes use `output_version: "1.0"`. Their JSON Schemas are `schemas/direct-v1.schema.json` and `schemas/layered-v1.schema.json`, exported from Pydantic by `scripts/export_output_schemas.py`. The pair in `examples/t07_pair.json` produces the same serialized final `Recipe`; IDs are UUID5 values derived from the source text hash, dish name and step-local ID. Regenerating the same input yields the same IDs. These IDs identify an extraction candidate, not a globally reviewed recipe.

## Field meaning and source support

- **Explicit**: the output gives a value and an exact `EvidenceSpan` (`start`, `end`, `quote`), where `source_text[start:end] == quote`. A quote existing somewhere else is insufficient. Numeric ingredient quantities require a complete number and unit adjacent to the named ingredient; `2` cannot be inferred from `12个`. Servings require a complete number with `人` or `份`. Explicit step duration must cite that step's name and a parseable number plus `小时`/`分钟`/`分`/`秒`. A resource count above one requires the complete number and a resource counter (`2口炒锅`, `炒锅2口`) attached to that resource in the same sentence clause as the target operation; a nearby `2分钟` or a different sentence's inventory count is not a step resource count. Broad evidence is split on sentence/list separators and Unicode line breaks; field punctuation such as `鸡蛋：2个`, fraction slash, range hyphen and decimal point remains in the value phrase. Route A also checks the claimed numeric resource quantity. These checks are conservative; T09 adds semantic review for relation meaning and resource scheduling.
- **Estimated**: a value and nonempty reason are required; the converter adds its path to `Recipe.estimated_fields` (and an estimated-duration note on B steps). No estimate is treated as source fact. T01 `TaskResult.program_default_fields` identifies model defaults separately.
- **Unknown**: source explicitly says an unknown or nonnumeric amount such as `适量`; it must be supported by a span. Unknown servings can cite source wording but have no numeric value. Unknown step duration cannot make a schedulable Recipe.
- **Missing**: source provides no value; no evidence or numeric value is allowed. Ingredient quantity stays empty and parses to `Amount.kind=unknown`. Missing servings use the existing Recipe default 2 and remain marked in the T01 result envelope as `recipe.servings` program default. Missing step duration raises `InsufficientSource`; the caller must return a non-success status and request confirmation, or provide an authorized estimate with a reason.

A route A claim set must cover every named ingredient/step, quantity, duration, dependency, resource demand, hold and continuous group exactly once. Explicit optional servings, holding time, ingredient role, task notes and attention type also require claims. B keeps local IDs only in the model output; program-generated IDs, unit parsing and source defaults do not become explicit source facts. The two route schemas do not share model weights or template assumptions with the Qwen3.5 comparison model.

## Graph and resource constraints

- A dependency has a known local predecessor plus a span with an ordering cue. Unknown IDs, duplicate edges and cycles fail conversion. Mere text adjacency never creates an edge.
- Resource aliases map to the existing resource enum (`burner`, `wok`, `pot`, `steamer`, `rice_cooker`, `air_fryer`, `oven`, `microwave`, `board`, `knife`, `large_bowl`, `bowl`, `plate`). Unknown resources fail. A held resource cannot simultaneously appear as a task demand during the hold interval.
- A hold cites its resource and acquisition/release relation; endpoints must refer to tasks. The existing Recipe graph check requires release after acquisition. A continuous group cites a strong continuity cue (`立即`, `马上`, `连续`, `不停`, `紧接着`, `随即`, `趁热`); an ordinary `然后` or adjacent steps are insufficient. Nonzero `max_gap_seconds` must be explicitly supported by the cited time.
- `Recipe` and `cook_scheduler.models.Request` validate DAG references, cycles, group overlap and resource syntax. T09 must still audit whether a cited ordering phrase really implies a **critical** prerequisite, whether a hold interval is semantically correct, and whether a continuous operation is genuinely mandatory. These checks cannot be inferred from a matching substring alone.

## Validation commands

```sh
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/make_t07_examples.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/export_output_schemas.py
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python -m pytest -q finetuning/tests/test_output_contract.py
```

The checked-in example and schemas are compared to runtime conversion/models in tests. They are self-authored fixtures, not teacher outputs, reviewed labels, or performance measurements.
