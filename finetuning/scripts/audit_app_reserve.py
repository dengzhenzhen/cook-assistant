"""Replay the App 2k pack and screen unused rows against local App split and evaluation files."""

import argparse
import json
import re
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

from pack_app_sft import ROOT, _file_sha, compact, load_pinned_tokenizer, pack, sha, unique
from run_app_sft import dataset


def read(path):
    with path.open(encoding="utf8") as stream:
        for line in stream:
            yield json.loads(line, object_pairs_hook=unique)


def norm(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def keys(row):
    yield "receipt", row["receipt"]
    for key in ("source_id", "source_url", "group"):
        if row.get(key):
            yield key, row[key]
    if "messages" in row:
        text = row["messages"][1]["content"]
        yield "name", norm(row["name"])
        yield "text", sha(norm(text))
        body = text.partition("\n")[2] or text
        yield "body", sha(norm(body))
        if "做法：" in body:
            yield "steps", sha(norm(body.partition("做法：")[2]))


def replay(batch, model):
    data = batch / "pack-v1"
    train, val = dataset(data)
    manifest = json.loads((data / "manifest.json").read_bytes(), object_pairs_hook=unique)
    if len(val) != 16 or manifest["eligible"] != 2034 or manifest["validation_target"] != 16:
        raise ValueError("Unexpected App pack size")
    with tempfile.TemporaryDirectory() as tmp:
        args = SimpleNamespace(
            inputs=batch / "inputs.jsonl",
            records=batch / "live/records.jsonl",
            output=Path(tmp) / "replay",
            normalize_optional=manifest["normalize_optional"],
            app_defaults=manifest["app_defaults"],
            validation=34,
        )
        actual = pack(args, *load_pinned_tokenizer(model, ROOT / "environment.json"))
        for key in ("files", "validation_target"):
            actual.pop(key)
            manifest.pop(key)
        if actual != manifest or actual["eligible"] + sum(actual["rejected"].values()) != 2227:
            raise ValueError("Pack replay or ledger mismatch")
        replay_train = list(read(args.output / "train.jsonl"))
        replay_val = list(read(args.output / "validation.jsonl"))
        if replay_train != train or replay_val[:16] != val or len(replay_val) != 34:
            raise ValueError("Published selection mismatch")
        return replay_val[16:]


def inspect(root, reserve):
    batch = root / "data/app-2k-v1"
    used = defaultdict(set)
    checked = {}
    references = set()
    for version in ("app-2k-v1/pack-v1", "app-smoke-v1", "app-smoke-v2"):
        for split in ("train", "validation"):
            references.add(root / "data" / version / f"{split}.jsonl")
    for folder in (root / "artifacts").glob("app-*"):
        references.update(folder.rglob("*.jsonl"))
    for required in (
        "app-2k-eval-v1/adapter.jsonl",
        "app-2k-eval-v1/base.jsonl",
        "app-2k-v1/predictions.jsonl",
    ):
        references.add(root / "artifacts" / required)
    for path in sorted(references):
        name = str(path.relative_to(root))
        checked[name] = _file_sha(path)
        for row in read(path):
            for key in keys(row):
                used[key].add(name)
    previous = batch / "check-2016/unpublished.jsonl"
    unpublished = {row["receipt"] for row in read(previous)}
    checked[str(previous.relative_to(root))] = _file_sha(previous)
    receipts = {row["receipt"] for row in reserve}
    lines = {}
    for i, record in enumerate(read(batch / "live/records.jsonl"), 1):
        digest = sha(compact(record["response"]))
        if digest in receipts:
            if digest in lines:
                raise ValueError("Ambiguous record")
            lines[digest] = i
    candidates = []
    totals = Counter()
    for row in reserve:
        receipt = row["receipt"]
        overlap = {k: sorted(used[k, v]) for k, v in keys(row) if used[k, v]}
        totals.update(overlap.keys())
        candidates.append(
            dict(
                receipt=receipt,
                source_id=row["source_id"],
                source_url=row["source_url"],
                name=row["name"],
                group=row["group"],
                record_line=lines[receipt],
                overlap=overlap,
                previously_screened_unpublished=receipt in unpublished,
            )
        )
    return dict(
        scope="quarantine_only_local_app_exact_checks",
        gold_eligible=False,
        training_eligible=False,
        independent_validation_verified=False,
        manifest_sha256=_file_sha(batch / "pack-v1/manifest.json"),
        records_sha256=_file_sha(batch / "live/records.jsonl"),
        checked_files=checked,
        count=len(candidates),
        overlap_counts=dict(totals),
        without_detected_overlap=sum(not r["overlap"] for r in candidates),
        previously_screened_unpublished=sum(
            r["previously_screened_unpublished"] for r in candidates
        ),
        candidates=candidates,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = inspect(
        args.root, replay(args.root / "data/app-2k-v1", args.root / "models/qwen3-0.6b")
    )
    with args.output.open("x", encoding="utf8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in result.items() if k not in ("checked_files", "candidates")}))
