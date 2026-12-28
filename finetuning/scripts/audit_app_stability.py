"""Compare two complete, bound App engineering evaluations without emitting recipe text."""

import argparse
import json
from pathlib import Path

from pack_app_sft import unique
from run_app_sft import _file_sha, dataset
from score_app_qwen35 import ARCHIVE, bindings, check_prediction, prefixes, verify_prefixes
from score_app_smoke import CHECKS, assess, indexed, reject_constant


def canonical(text):
    try:
        obj = json.loads(text, parse_constant=reject_constant, object_pairs_hook=unique)
        if isinstance(obj, dict):
            return json.dumps(obj, sort_keys=True, allow_nan=False)
    except (ValueError, RecursionError):
        pass
    return None


def compare(refs, first, repeat):
    receipts = [row["receipt"] for row in refs]
    if (
        len(set(receipts)) != 16
        or len(refs) != 16
        or list(first) != receipts
        or list(repeat) != receipts
    ):
        raise ValueError("Expected 16 ordered unique prediction receipts")
    changes = {k: [] for k in ("text", "json_object", *CHECKS)}
    passed = {k: [0, 0] for k in CHECKS}
    invalid = []
    for ref in refs:
        key = ref["receipt"]
        a, b = first[key]["prediction"], repeat[key]["prediction"]
        scores = [assess(text, ref["name"]) for text in (a, b)]
        if a != b:
            changes["text"].append(key)
        objects = [canonical(text) for text in (a, b)]
        if None in objects:
            invalid.append(key)
        if None in objects or objects[0] != objects[1]:
            changes["json_object"].append(key)
        for k in CHECKS:
            for i, score in enumerate(scores):
                passed[k][i] += int(score[k])
            if scores[0][k] != scores[1][k]:
                changes[k].append(key)
    return dict(
        count=16,
        passed_first_repeat=passed,
        non_comparable_objects=invalid,
        agreement={
            k: dict(count=16 - len(keys), rate=(16 - len(keys)) / 16, different_receipts=keys)
            for k, keys in changes.items()
        },
    )


def audit(root):
    data = root / "data/app-2k-v1/pack-v1"
    _, refs = dataset(data)
    manifest = _file_sha(data / "manifest.json")
    dirs = {
        name: [root / "artifacts" / f"app-2k-{name}{suffix}-v1" for suffix in ("", "-repeat")]
        for name in ("eval", "q35")
    }
    pins = {}
    for name, paths in dirs.items():
        first, second = [
            json.loads((p / "binding.json").read_bytes(), object_pairs_hook=unique) for p in paths
        ]
        if first != second:
            raise ValueError("Different run bindings")
        pins[name] = first
    bindings(manifest, pins["eval"], pins["q35"])
    prompts = prefixes(refs, root / "models/qwen3.5-0.8b", root / "comparison/.venv/bin/python")
    results = {}
    for side, folder, stem in (
        ("qwen3_base", "eval", "base"),
        ("qwen3_lora", "eval", "adapter"),
        ("qwen35_base", "q35", "base"),
    ):
        paths = [p / f"{stem}.jsonl" for p in dirs[folder]]
        hashes = [_file_sha(p) for p in paths]
        first, second = map(indexed, paths)
        if folder == "q35":
            for run in (first, second):
                for item in run.values():
                    check_prediction(item, pins["q35"])
                verify_prefixes(prompts, pins["q35"], run.values())
        elif hashes[0] != ARCHIVE[stem]:
            raise ValueError("First evaluation differs from archived baseline")
        results[side] = dict(prediction_sha256=hashes, **compare(refs, first, second))
    return dict(
        scope="engineering_repeat_only",
        manifest=manifest,
        binding_sha256={k: _file_sha(v[0] / "binding.json") for k, v in dirs.items()},
        results=results,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = json.dumps(audit(args.root), indent=2, allow_nan=False)
    if args.output:
        with args.output.open("x", encoding="utf8") as out:
            out.write(report + "\n")
    else:
        print(report)
