# T05 public source candidates

`manifest.json` lists 60 original Markdown recipes from `Anduin2017/HowToCook` at commit `58c1b9af7900a9489c340bca39ef94a9a62314b1`. The accompanying `LICENSE` is the upstream root license at that commit. The manifest records each fixed URL, UTC fetch time, original Git blob SHA-1, UTF-8 content SHA-256, source/family ID and license basis. It deliberately contains no recipe body.

The complete JSONL lives in ignored `finetuning/data/public-candidates/sources.jsonl`. On this workspace it was copied from the GitHub connector export at `/tmp/recipe-distillation-public-candidates.jsonl`; the manifest's `dataset_sha256` verifies the whole file. If restoring elsewhere, obtain the same fixed commit from the public upstream repository, extract each `dishes/...md` path named in the fixed URLs as raw UTF-8 text, verify its Git blob SHA-1 and content SHA-256 against the manifest, and write JSONL rows with the listed provenance fields plus `raw_text`. Preserve the listed UTC `fetched_at` and `license_basis`. Do not substitute the latest branch content. Then run:

```sh
python3 finetuning/scripts/verify_public_candidates.py finetuning/provenance/t05_public_candidates/manifest.json finetuning/data/public-candidates/sources.jsonl
PYTHONPATH=backend:finetuning/src /root/cook-assistant/.venv/bin/python finetuning/scripts/collect_sources.py --database finetuning/data/sources.sqlite import finetuning/data/public-candidates/sources.jsonl
```

These are unreviewed, uncleaned candidates from one repository, not 2–3 independent sources for each dish, not DeepSeek Fetch results, and not training or gold data. The manifest records `training_eligible: false` and `deepseek_calls: 0`.
