# Expanded pool cleaning receipt

On 2026-11-19, MAIN used the independently accepted T06 implementation in main `a6eeb1d` on the 351-source T05 pool. This is a new immutable cohort; the original 60-source cleaning and calibration queue are unchanged.

```sh
PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/clean_sources.py --database finetuning/data/public-pool/howtocook-58c1b9a-v1/sources.sqlite --output-root finetuning/data/public-pool-clean --version howtocook-351-v1 --snapshot-root finetuning/data/public-pool-snapshots
PYTHONPATH=backend:finetuning/src .venv/bin/python finetuning/scripts/verify_snapshot.py finetuning/data/public-pool-snapshots/howtocook-351-v1
```

Both commands exited 0: 351 clean records, 351 provisional clusters, zero quarantine, 100 pending review pairs; the snapshot verified 702 raw/clean layer records. Counts and hashes are retained in these metadata manifests. Complete source and derived bodies remain in ignored local data directories.

Human-reviewed pairs: **0**. Threshold `0.88` is **not calibrated**. Training eligibility is **false**. A conservative automated preflight and zero quarantine do not imply human approval, scheduling completeness, near-duplicate correctness, teacher labels or gold status. The snapshot has no labeled, reviewed or split records. No paid request or training was run.
