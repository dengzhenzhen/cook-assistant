# Extended public source candidate pool

This version extends the original 60-file cohort to 351 non-template, non-drink Markdown files from the same fixed HowToCook commit. The initial 60 originals and their immutable manifests remain unchanged; they are included in 351, not added to that count.

`manifest.json` records all per-file URLs, Git blob SHA-1, content SHA-256, UTC fetch times, upstream Unlicense declaration, and the 60-file parent hash. Complete bodies live only in ignored `finetuning/data/public-pool/howtocook-58c1b9a-v1/sources.jsonl`; no body is included in this manifest. Two transient connector failures were retried once successfully. All 351 UTF-8 bodies match their pinned Git blob hashes and pass the existing conservative T05 body preflight. The preflight is not a human quality review.

This is one repository and one domain. It does not satisfy 2–3 independent sources for every dish. No teacher labels, human decisions or gold data have been created; `training_eligible`, `human_reviewed` and `gold` remain false. These raw candidates prepare future teacher/reviewer work without invoking a paid API.

Verify the locally retained body bundle with:

```sh
.venv/bin/python finetuning/scripts/verify_public_candidates.py finetuning/provenance/t05_howtocook_pool/manifest.json finetuning/data/public-pool/howtocook-58c1b9a-v1/sources.jsonl
```
