"""Offline Qwen3.5 text-only App engineering generations, no Gold claim."""

import argparse
import hashlib
import json
import os
from pathlib import Path

from run_app_sft import ROOT, _file_sha, dataset, padded_prompts, write_jsonl

from recipe_distillation.t23_training import (
    load_qwen35_text_model,
    load_qwen35_text_tokenizer,
    mask_qwen35_answer,
    verify_qwen35_text_files,
)

PROFILE = ROOT / "configs/t23-qwen3.5-0.8b-profile.json"


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def prediction(tokens, tokenizer, limit):
    if tokenizer.eos_token_id in tokens:
        tokens = tokens[: tokens.index(tokenizer.eos_token_id) + 1]
        stop = "eos"
    elif len(tokens) == limit:
        stop = "length"
    else:
        raise ValueError("Unknown generation stop")
    text = tokenizer.decode(tokens, skip_special_tokens=True, clean_up_tokenization_spaces=False)
    return dict(prediction=text, output_tokens=len(tokens), stop=stop)


def evaluate(samples, binding, out, resume, generate):
    if len(samples) != 16 or len({s["receipt"] for s in samples}) != 16:
        raise ValueError("Expected 16 unique validation receipts")
    path = out / "binding.json"
    file = out / "base.jsonl"
    if resume:
        if json.loads(path.read_bytes()) != binding:
            raise ValueError("Binding mismatch")
    else:
        out.mkdir(parents=True, exist_ok=False)
        path.write_text(json.dumps(binding), encoding="utf8")
    prior = [json.loads(line) for line in file.read_bytes().splitlines()] if file.exists() else []
    if len(prior) > 16 or len(prior) % 4:
        raise ValueError("Invalid batch boundary")
    for i, record in enumerate(prior):
        checksum = record.pop("checksum")
        if (
            record["receipt"] != samples[i]["receipt"]
            or record["binding_sha256"] != digest(binding)
            or record["input_tokens"] != samples[i]["feature"]["prefix_tokens"]
            or digest(record) != checksum
        ):
            raise ValueError("Corrupted or unmatched predictions")
        record["checksum"] = checksum
    for start in range(len(prior), 16, 4):
        batch = samples[start : start + 4]
        for item, result in zip(batch, generate([s["feature"] for s in batch]), strict=True):
            record = dict(
                receipt=item["receipt"],
                input_tokens=item["feature"]["prefix_tokens"],
                binding_sha256=digest(binding),
                **result,
            )
            record["checksum"] = digest(record)
            prior.append(record)
        write_jsonl(file, prior)
        print(f"Qwen3.5 base {len(prior)}/16", flush=True)


def run(args):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    import transformers

    _, rows = dataset(args.data)
    pin = verify_qwen35_text_files(args.model, PROFILE)
    tokenizer, tokenizer_pin = load_qwen35_text_tokenizer(args.model, PROFILE)
    samples = [
        dict(receipt=r["receipt"], feature=mask_qwen35_answer(tokenizer, r["messages"], 4096))
        for r in rows
    ]
    binding = dict(
        scope="engineering_only",
        manifest=_file_sha(args.data / "manifest.json"),
        model=pin,
        tokenizer=tokenizer_pin,
        tokenizer_sha256=_file_sha(args.model / "tokenizer.json"),
        transformers=transformers.__version__,
        torch=str(torch.__version__),
        batch_size=4,
        context=4096,
        max_new_tokens=2048,
        dtype="float16",
        do_sample=False,
        num_beams=1,
        prompts_sha256=digest(
            [s["feature"]["input_ids"][: s["feature"]["prefix_tokens"]] for s in samples]
        ),
    )
    model = None

    @torch.inference_mode()
    def generate(features):
        nonlocal model
        if model is None:
            model = load_qwen35_text_model(args.model, pin, torch).cuda().eval()
        ids, masks, limit = padded_prompts(features, 4096, tokenizer.pad_token_id)
        output = model.generate(
            input_ids=torch.tensor(ids, device="cuda"),
            attention_mask=torch.tensor(masks, device="cuda"),
            do_sample=False,
            num_beams=1,
            max_new_tokens=limit,
            eos_token_id=tokenizer.eos_token_id,
            pad_token_id=tokenizer.pad_token_id,
            use_cache=True,
        )
        return [
            prediction(tokens, tokenizer, limit) for tokens in output[:, len(ids[0]) :].tolist()
        ]

    evaluate(samples, binding, args.output, args.resume, generate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--model", type=Path, default=ROOT / "models/qwen3.5-0.8b")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    run(parser.parse_args())
