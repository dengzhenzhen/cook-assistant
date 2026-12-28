# T06 offline clean run

`manifest.json` records hashes and counts of the ignored run `finetuning/data/t06/howtocook-58c1b9a-t06v7/`. It contains no original or cleaned recipe bodies. The input is the fixed T05 public candidate JSONL described in `../t05_public_candidates/`; its SHA-256 is pinned in this manifest. Restore that ignored input first, then use `finetuning/scripts/clean_sources.py` with a new run version and `--snapshot-root` to regenerate the clean bundle and T03 raw/clean snapshot. The run refuses to overwrite existing versions.

The 100 entries in `review_pairs.jsonl` are a queue for human review, not reviewed decisions. The provisional threshold and all resulting family clusters require review before leakage-safe data splitting. `training_eligible` remains `false`.
