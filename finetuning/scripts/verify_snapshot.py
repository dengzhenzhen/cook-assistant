"""Verify counts and SHA256s of a T03 snapshot manifest."""

import argparse
from pathlib import Path

from recipe_distillation.data_store import verify_snapshot

parser = argparse.ArgumentParser()
parser.add_argument("snapshot", type=Path)
args = parser.parse_args()
manifest = verify_snapshot(args.snapshot)
print(f"verified {manifest['version']}: {sum(v['count'] for v in manifest['files'].values())} layer records")
