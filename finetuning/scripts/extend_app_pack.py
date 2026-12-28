"""Extend the pinned App engineering split without moving holdouts."""

import argparse
import json
from collections import Counter

from pack_app_sft import (
    ROOT,
    SYSTEM,
    Path,
    _file_sha,
    eligible,
    load_pinned_tokenizer,
    sha,
    write_rows,
)
from run_app_sft import PACK, dataset
from service.deepseek import parse_result

from recipe_distillation.semantic_validation import (
    RULE_VERSION,
    missing_explicit_edges,
    missing_explicit_steps,
)


def keys(row):
    return {(key, row[key]) for key in ("source_id", "source_url", "receipt", "name", "group")} | {
        ("source", sha("".join(row["messages"][1]["content"].split()))),
        ("answer", sha(row["messages"][2]["content"])),
    }


def select(existing, candidates):
    seen = set()
    reasons = Counter()
    for row in existing:
        seen.update(keys(row))
    additions = []
    for row in candidates:
        identity = keys(row)
        if seen & identity:
            reasons["overlap"] += 1
            continue
        source = row["messages"][1]["content"]
        recipe = parse_result(row["messages"][2]["content"], "text")
        if missing_explicit_edges(source, recipe) or missing_explicit_steps(source, recipe):
            reasons["semantic_review"] += 1
            continue
        additions.append(row)
        seen.update(identity)
    reasons["batch_remainder"] = len(additions) % 8
    return additions[: len(additions) // 8 * 8], reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("original", "inputs", "records", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    args.normalize_optional = args.app_defaults = True
    if _file_sha(args.original / "manifest.json") != PACK:
        parser.error("original pack mismatch")
    train, validation = dataset(args.original)
    metadata = json.loads((args.original / "manifest.json").read_bytes())
    tokenizer, info = load_pinned_tokenizer(ROOT / "models/qwen3-0.6b", ROOT / "environment.json")
    if metadata["system_sha256"] != sha(SYSTEM) or metadata["tokenizer"] != info:
        parser.error("system or tokenizer changed")
    rows, rejected, digest = eligible(args, tokenizer)
    extra, excluded = select(train + validation, rows)
    if not extra:
        parser.error("insufficient eligible additions")
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    files = {
        "train.jsonl": write_rows(args.output / "train.jsonl", train + extra),
        "validation.jsonl": write_rows(args.output / "validation.jsonl", validation),
    }
    if files["validation.jsonl"] != metadata["files"]["validation.jsonl"]:
        raise ValueError("holdout changed")
    report = dict(
        engineering_only=True,
        parent_sha256=PACK,
        system_sha256=sha(SYSTEM),
        tokenizer=info,
        files=files,
        inputs_sha256=_file_sha(args.inputs),
        records_sha256=digest,
        added=len(extra),
        rejected=dict(rejected),
        excluded=dict(excluded),
        rule_version=RULE_VERSION,
        normalize_optional=True,
        app_defaults=True,
    )
    (args.output / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
