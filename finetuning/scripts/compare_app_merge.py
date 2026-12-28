"""Engineering-only Qwen3 LoRA merge parity study. No conversion or release."""

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

from evaluate_app_sft import ENV, MODEL, dataset, padded_prompts, verify, write_jsonl
from score_app_qwen35 import ARCHIVE
from score_app_smoke import CHECKS, assess, indexed

from recipe_distillation.pilot_training import _file_sha, mask_assistant_answer
from recipe_distillation.split_pack import load_pinned_tokenizer


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def compare(validation, before, after):
    receipts = [r["receipt"] for r in validation]
    if (
        len(set(receipts)) != 16
        or len(receipts) != 16
        or list(before) != receipts
        or list(after) != receipts
    ):
        raise ValueError("Expected the same 16 ordered validation receipts")
    rows = []
    for ref in validation:
        key = ref["receipt"]
        a, b = before[key]["prediction"], after[key]["prediction"]
        rows.append(
            dict(
                receipt=key,
                text_equal=a == b,
                premerge_sha256=text_hash(a),
                merged_sha256=text_hash(b),
                premerge=assess(a, ref["name"]),
                merged=assess(b, ref["name"]),
            )
        )
    return dict(
        count=len(rows),
        rows=rows,
        different_receipts=[r["receipt"] for r in rows if not r["text_equal"]],
        passed={
            side: {k: sum(r[side][k] for r in rows) for k in CHECKS}
            for side in ("premerge", "merged")
        },
    )


def verify_weights(original, reloaded):
    import torch

    if not original or original.keys() != reloaded.keys():
        raise ValueError("Reloaded weight keys mismatch")
    for key, value in original.items():
        other = reloaded[key]
        if (
            value.dtype != other.dtype
            or value.shape != other.shape
            or not torch.isfinite(value).all()
            or not torch.equal(value, other)
        ):
            raise ValueError(f"Reloaded weight mismatch: {key}")


def prompts(tokenizer, validation):
    features = [mask_assistant_answer(tokenizer, r["messages"], 4096) for r in validation]
    return [
        padded_prompts(features[i : i + 4], 4096, tokenizer.pad_token_id) for i in range(0, 16, 4)
    ]


def generate(model, tokenizer, batches, validation, path):
    import torch

    records = []
    with torch.inference_mode():
        for i, (ids, masks, limit) in enumerate(batches):
            output = model.generate(
                input_ids=torch.tensor(ids, device=model.device),
                attention_mask=torch.tensor(masks, device=model.device),
                do_sample=False,
                num_beams=1,
                max_new_tokens=limit,
                pad_token_id=tokenizer.pad_token_id,
                use_cache=True,
            )
            texts = tokenizer.batch_decode(
                output[:, len(ids[0]) :],
                skip_special_tokens=True,
                clean_up_tokenization_spaces=False,
            )
            for row, text in zip(validation[4 * i : 4 * i + 4], texts, strict=True):
                records.append(dict(receipt=row["receipt"], prediction=text))
            write_jsonl(path, records)
            print(f"{path.stem} {len(records)}/16", flush=True)


def historical_agreement(current, archive):
    if list(current) != list(archive) or len(current) != 16:
        raise ValueError("Historical receipt mismatch")
    different = [k for k in current if current[k]["prediction"] != archive[k]["prediction"]]
    return dict(
        equal=16 - len(different), rate=(16 - len(different)) / 16, different_receipts=different
    )


def run(args):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM

    args.batch_size = 4
    binding = verify(args)
    _, validation = dataset(args.data)
    history = args.evaluation / "adapter.jsonl"
    if (
        json.loads((args.evaluation / "binding.json").read_bytes()) != binding
        or _file_sha(history) != ARCHIVE["adapter"]
    ):
        raise ValueError("Historical merged evaluation binding or checksum mismatch")
    after = indexed(history)
    if len(validation) != 16 or list(after) != [r["receipt"] for r in validation]:
        raise ValueError("Historical receipt mismatch")
    tokenizer, info = load_pinned_tokenizer(MODEL, ENV)
    batches = prompts(tokenizer, validation)
    out = args.output.resolve()
    if any(
        out.is_relative_to(path.resolve())
        for path in (args.training, args.data, args.evaluation, MODEL)
    ):
        raise ValueError("Separate engineering output directory required")
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    metadata = dict(
        scope="engineering_only",
        release_eligible=False,
        conversion_approved=False,
        binding=binding,
        tokenizer=info,
        historical_merged_prediction_sha256=_file_sha(history),
        prompt_batches_sha256=text_hash(json.dumps(batches)),
        do_sample=False,
        num_beams=1,
        dtype="float16",
    )
    (out / "binding.json").write_text(json.dumps(metadata, indent=2), encoding="utf8")

    def load(path):
        return AutoModelForCausalLM.from_pretrained(
            path,
            local_files_only=True,
            trust_remote_code=False,
            use_safetensors=True,
            torch_dtype=torch.float16,
            attn_implementation="sdpa",
        ).eval()

    model = PeftModel.from_pretrained(
        load(MODEL).cuda(), str(args.training / "adapter"), local_files_only=True
    ).eval()
    generate(model, tokenizer, batches, validation, out / "premerge.jsonl")
    model = model.merge_and_unload(safe_merge=True).eval().cpu()
    folder = out / "merged-hf.pending"
    model.save_pretrained(folder, safe_serialization=True)
    # Preserve the exact locked tokenizer bytes rather than reserializing metadata.
    for name in ("tokenizer.json", "tokenizer_config.json"):
        shutil.copyfile(MODEL / name, folder / name)
    restored, pin = load_pinned_tokenizer(folder, ENV)
    if pin != info or prompts(restored, validation) != batches:
        raise ValueError("Reloaded tokenizer mismatch")
    reloaded = load(folder)
    verify_weights(model.state_dict(), reloaded.state_dict())
    generate(reloaded.cuda().eval(), restored, batches, validation, out / "reloaded.jsonl")
    current = indexed(out / "reloaded.jsonl")
    results = compare(validation, indexed(out / "premerge.jsonl"), current)
    results.update(
        metadata,
        historical_merged_agreement=historical_agreement(current, after),
        merged_prediction_sha256=_file_sha(out / "reloaded.jsonl"),
        premerge_prediction_sha256=_file_sha(out / "premerge.jsonl"),
        verified_weight_count=len(model.state_dict()),
        hf_sha256={p.name: _file_sha(p) for p in folder.iterdir() if p.is_file()},
    )
    folder.rename(out / "merged-hf")
    (out / "report.json").write_text(json.dumps(results, indent=2), encoding="utf8")
    print(json.dumps(results["passed"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data", "training", "evaluation", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    run(parser.parse_args())
