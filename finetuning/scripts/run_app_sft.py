"""Train one offline App engineering epoch. No production or gold eligibility."""

import argparse
import json
import math
import os
import random
import time
from pathlib import Path

from run_app_smoke import ENV, MODEL, ROOT, padded_prompts, read_rows

from recipe_distillation.pilot_training import PilotConfig, _file_sha, mask_assistant_answer
from recipe_distillation.split_pack import load_pinned_tokenizer

CONFIG = ROOT / "configs/t15-pilot-v1.json"


def dataset(directory):
    files = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))["files"]
    splits = []
    receipts = set()
    for name in ("train.jsonl", "validation.jsonl"):
        path = directory / name
        count = files[name]["count"]
        if type(count) is not int or (count != 2000 if name == "train.jsonl" else count < 8):
            raise ValueError("Expected 2000 training and at least 8 validation records")
        if _file_sha(path) != files[name]["sha256"]:
            raise ValueError(f"Hash mismatch for {name}")
        rows = read_rows(path, count)
        for row in rows:
            if not row["group"] or not row["receipt"] or row["receipt"] in receipts:
                raise ValueError("Missing group or missing/duplicate receipt")
            receipts.add(row["receipt"])
        splits.append(rows)
    train, validation = splits
    if {r["group"] for r in train} & {r["group"] for r in validation}:
        raise ValueError("Group overlaps train and validation")
    return train, validation


def answer_pair(feature):
    # The token before each supervised label predicts that label, including EOS.
    start = feature["prefix_tokens"]
    end = start + feature["answer_tokens_with_eos"]
    return feature["input_ids"][:end - 1], feature["labels"][start:end]


def check_resume(state, binding, steps):
    if state["binding"] != binding or not 0 < state["step"] <= steps:
        raise ValueError("Checkpoint data, model, configuration or step mismatch")
    if len(state["history"]) != state["step"]:
        raise ValueError("Checkpoint history mismatch")


def configure_checkpointing(model, memory_bytes, force):
    enabled = force or memory_bytes < 20 * 2**30
    if enabled:
        # Non-reentrant recomputation preserves autocast and LoRA dropout RNG even
        # with frozen embeddings. Resume restores the checkpoint RNG after setup.
        model.gradient_checkpointing_enable(
            gradient_checkpointing_kwargs={"use_reentrant": False, "preserve_rng_state": True}
        )
    return enabled


def write_jsonl(path, rows):
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    temp.replace(path)


def run(args, progress):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    from peft import (
        LoraConfig,
        PeftModel,
        get_peft_model,
        get_peft_model_state_dict,
        set_peft_model_state_dict,
    )
    from transformers import AutoModelForCausalLM, set_seed

    config = PilotConfig.model_validate_json(CONFIG.read_bytes())
    set_seed(config.seed)
    train, validation = dataset(args.data)
    random.Random(config.seed).shuffle(train)
    pins = json.loads(ENV.read_text())["student"]
    for name, key in [("model.safetensors", "model_safetensors_sha256"),
                      ("config.json", "config_sha256")]:
        if _file_sha(MODEL / name) != pins[key]:
            raise ValueError(f"Hash mismatch for {name}")
    tokenizer, info = load_pinned_tokenizer(MODEL, ENV)
    context = config.max_context_tokens
    accumulation = config.gradient_accumulation_steps
    steps = len(train) // accumulation
    if (config.epochs, accumulation, context, config.rank, config.learning_rate) != (1, 8, 4096, 16, 1e-4):
        raise ValueError("Unexpected App SFT configuration")
    out = args.output
    checkpoint = out / "checkpoint.pt"
    binding = {"manifest": _file_sha(args.data / "manifest.json"), "config": _file_sha(CONFIG),
               "student": pins}
    state = None
    if args.resume:
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
        check_resume(state, binding, steps)
    else:
        out.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    history = state["history"] if state else []
    report = {"scope": "app_engineering_sft", "production_eligible": False,
              "binding": binding, "tokenizer": info, "config": config.model_dump(),
              "gpu": torch.cuda.get_device_name(), "train_count": len(train),
              "validation_count": len(validation), "steps": steps, "history": history,
              "resumed_from": len(history)}

    def save(status):
        report.update(status=status, step=len(history), session_seconds=time.monotonic() - started,
                      peak_bytes=torch.cuda.max_memory_allocated())
        temp = out / "metrics.tmp"
        temp.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
        temp.replace(out / "metrics.json")
        print(json.dumps({"status": status, "step": len(history),
                          "latest": history[-1] if history else None}), flush=True)

    def base():
        return AutoModelForCausalLM.from_pretrained(
            MODEL, local_files_only=True, trust_remote_code=False, use_safetensors=True,
            torch_dtype=torch.float16, attn_implementation="sdpa").cuda()

    def features(rows):
        return [mask_assistant_answer(tokenizer, row["messages"], context) for row in rows]

    progress.append(save)
    save("tokenizing")
    training, evaluation = features(train), features(validation)
    adapter = LoraConfig(task_type="CAUSAL_LM", r=config.rank, lora_alpha=2 * config.rank,
                         lora_dropout=0.05, target_modules=["q_proj", "k_proj", "v_proj",
                         "o_proj", "gate_proj", "up_proj", "down_proj"])
    model = get_peft_model(base(), adapter)
    report["gradient_checkpointing_policy"] = "forced" if args.gradient_checkpointing else "auto"
    report["gradient_checkpointing"] = configure_checkpointing(
        model, torch.cuda.get_device_properties(0).total_memory, args.gradient_checkpointing
    )
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=config.learning_rate)
    scaler = torch.amp.GradScaler("cuda", init_scale=128)

    def loss(feature):
        ids, labels = answer_pair(feature)
        with torch.autocast("cuda", dtype=torch.float16):
            logits = model(input_ids=torch.tensor([ids], device="cuda"),
                           logits_to_keep=len(labels), use_cache=False).logits
            return torch.nn.functional.cross_entropy(logits[0], torch.tensor(labels, device="cuda"))

    @torch.no_grad()
    def evaluate():
        model.eval()
        value = sum(loss(row).item() for row in evaluation) / len(evaluation)
        if not math.isfinite(value):
            raise ValueError("Non-finite validation loss")
        return value

    if state:
        set_peft_model_state_dict(model, state["adapter"])
        optimizer.load_state_dict(state["optimizer"])
        scaler.load_state_dict(state["scaler"])
        torch.set_rng_state(state["cpu_rng"])
        torch.cuda.set_rng_state(state["cuda_rng"])
        report["validation_loss_before"] = state["before"]
        del state
    else:
        save("evaluating_base")
        report["validation_loss_before"] = evaluate()

    model.train()
    save("training")
    while len(history) < steps:
        step = len(history) + 1
        begin = time.monotonic()
        batch = training[(step - 1) * accumulation:step * accumulation]
        total = torch.zeros((), device="cuda")
        optimizer.zero_grad(set_to_none=True)
        for row in batch:
            value = loss(row) / accumulation
            total += value.detach()
            scaler.scale(value).backward()
        scaler.unscale_(optimizer)
        norm = torch.nn.utils.clip_grad_norm_(params, 1.0)
        if not math.isfinite(total.item()):
            raise ValueError("Non-finite training loss")
        scale = scaler.get_scale()
        scaler.step(optimizer)
        scaler.update()
        if scaler.get_scale() < scale:
            if scaler.get_scale() < 1:
                raise ValueError("Repeated fp16 overflow")
            print(f"Retrying step {step} with loss scale {scaler.get_scale()}", flush=True)
            continue
        if not math.isfinite(norm.item()):
            raise ValueError("Non-finite gradient norm")
        torch.cuda.synchronize()
        seconds = time.monotonic() - begin
        tokens = sum(len(row["input_ids"]) for row in batch)
        history.append({"step": step, "loss": total.item(), "gradient_norm": norm.item(),
                        "gradient_checkpointing": report["gradient_checkpointing"],
                        "seconds": seconds, "tokens": tokens, "tokens_per_second": tokens / seconds})
        if step % 10 == 0 or step == steps:
            temp = out / "checkpoint.tmp"
            torch.save({"binding": binding, "step": step, "history": history,
                        "before": report["validation_loss_before"],
                        "adapter": get_peft_model_state_dict(model, save_embedding_layers=False),
                        "optimizer": optimizer.state_dict(), "scaler": scaler.state_dict(),
                        "cpu_rng": torch.get_rng_state(), "cuda_rng": torch.cuda.get_rng_state()}, temp)
            temp.replace(checkpoint)
        save("training")

    save("evaluating_adapter")
    report["validation_loss_after"] = evaluate()
    path = out / "adapter"
    model.save_pretrained(path, safe_serialization=True)
    del model, optimizer, params
    torch.cuda.empty_cache()
    save("generating")
    model = PeftModel.from_pretrained(base(), str(path), local_files_only=True).eval()
    model = model.merge_and_unload(safe_merge=True).eval()
    ids, masks, limit = padded_prompts(evaluation[:4], context, tokenizer.pad_token_id)
    inputs = torch.tensor(ids, device="cuda")
    with torch.inference_mode():
        generated = model.generate(input_ids=inputs, attention_mask=torch.tensor(masks, device="cuda"),
                                   do_sample=False, num_beams=1, max_new_tokens=limit,
                                   pad_token_id=tokenizer.pad_token_id, use_cache=True)
    texts = tokenizer.batch_decode(generated[:, inputs.shape[1]:], skip_special_tokens=True,
                                   clean_up_tokenization_spaces=False)
    write_jsonl(out / "validation.jsonl", validation[:4])
    write_jsonl(out / "predictions.jsonl", [
        {"receipt": row["receipt"], "prediction": text}
        for row, text in zip(validation[:4], texts, strict=True)])
    report["generated"] = len(texts)
    save("completed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true", help="Restore output/checkpoint.pt")
    parser.add_argument("--gradient-checkpointing", action="store_true",
                        help="Force activation recomputation even on GPUs with >=20 GiB; "
                             "repeat on resume to keep forcing it")
    args = parser.parse_args()
    if args.data.resolve() == args.output.resolve():
        parser.error("Output must differ from data directory")
    progress = []
    try:
        run(args, progress)
    except Exception:
        if progress:
            progress[0]("failed")
        raise


if __name__ == "__main__":
    main()
