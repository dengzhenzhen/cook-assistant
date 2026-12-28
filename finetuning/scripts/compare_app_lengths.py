"""Offline paired teacher-forcing length preflight, not a generation or Gold benchmark."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from run_app_sft import ENV, ROOT, _file_sha, dataset, load_pinned_tokenizer, mask_assistant_answer

from recipe_distillation.t23_training import load_qwen35_text_tokenizer, mask_qwen35_answer

CONTEXT = 4096


def measure(feature, eos):
    ids = feature["input_ids"]
    start = feature["prefix_tokens"]
    answer = feature["answer_tokens_with_eos"]
    end = start + answer
    if (
        start < 1
        or answer < 2
        or end > len(ids)
        or ids[end - 1] != eos
        or eos in ids[start : end - 1]
        or feature["labels"] != [-100] * start + ids[start:end] + [-100] * (len(ids) - end)
        or feature["masked_template_tail_tokens"] != len(ids) - end
    ):
        raise ValueError("Assistant mask mismatch")
    return dict(
        input_tokens=start,
        output_tokens=answer - 1,
        output_with_eos=answer,
        full_tokens=len(ids),
        ignored_tail=len(ids) - end,
        over_context=len(ids) > CONTEXT,
        over_generation_limit=answer > 2048,
    )


def run(data, models, comparison):
    manifest = _file_sha(data / "manifest.json")
    train, val = dataset(data)
    if len(val) != 16:
        raise ValueError("Expected 16 validation rows")
    if comparison:
        tokenizer, pin = load_qwen35_text_tokenizer(
            models / "qwen3.5-0.8b", ROOT / "configs/t23-qwen3.5-0.8b-profile.json"
        )
        mask = mask_qwen35_answer
    else:
        tokenizer, pin = load_pinned_tokenizer(models / "qwen3-0.6b", ENV)
        if json.loads((data / "manifest.json").read_bytes())["tokenizer"] != pin:
            raise ValueError("Pack tokenizer mismatch")
        mask = mask_assistant_answer
    records = []
    for split, rows in (("train", train), ("validation", val)):
        for row in rows:
            # Measure without truncating so oversized samples remain reportable.
            stats = measure(mask(tokenizer, row["messages"], sys.maxsize), tokenizer.eos_token_id)
            if not comparison and (
                stats["full_tokens"] != row["tokens"]
                or stats["output_with_eos"] != row["answer_tokens"]
            ):
                raise ValueError("Pack length mismatch")
            records.append(dict(receipt=row["receipt"], split=split, stats=stats))
    return dict(manifest=manifest, tokenizer=pin, records=records)


def pair(strict, comparison):
    if strict["manifest"] != comparison["manifest"]:
        raise ValueError("Different manifests")
    records = []
    for a, b in zip(strict["records"], comparison["records"], strict=True):
        if (a["receipt"], a["split"]) != (b["receipt"], b["split"]):
            raise ValueError("Different samples")
        records.append(
            dict(receipt=a["receipt"], split=a["split"], qwen3=a["stats"], qwen35=b["stats"])
        )
    summary = {}
    for key in ("qwen3", "qwen35"):
        summary[key] = {}
        for split in ("train", "validation"):
            values = [r[key] for r in records if r["split"] == split]
            summary[key][split] = dict(
                count=len(values),
                max_full=max(v["full_tokens"] for v in values),
                **{k: sum(v[k] for v in values) for k in values[0]},
            )
    return dict(
        scope="engineering_teacher_forcing_only",
        context=CONTEXT,
        generation_limit=2048,
        manifest=strict["manifest"],
        qwen3=strict["tokenizer"],
        qwen35=comparison["tokenizer"],
        summary=summary,
        records=records,
    )


def main():
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES="")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--models", type=Path, default=ROOT / "models")
    parser.add_argument(
        "--comparison-python", type=Path, default=ROOT / "comparison/.venv/bin/python"
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--comparison-worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.comparison_worker:
        print(json.dumps(run(args.data, args.models, True)))
        return
    if not args.output or args.output.exists():
        parser.error("Provide a new --output path")
    command = [
        str(args.comparison_python),
        __file__,
        "--comparison-worker",
        "--data",
        str(args.data),
        "--models",
        str(args.models),
    ]
    comparison = json.loads(subprocess.check_output(command))
    report = pair(run(args.data, args.models, False), comparison)
    with args.output.open("x", encoding="utf8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
    print(json.dumps(report["summary"]))


if __name__ == "__main__":
    main()
