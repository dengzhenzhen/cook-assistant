"""Offline App engineering smoke only. This run cannot qualify a formal pilot."""

import argparse
import json
import math
import os
import time
from pathlib import Path

from recipe_distillation.pilot_training import PilotConfig, _file_sha, mask_assistant_answer
from recipe_distillation.split_pack import load_pinned_tokenizer

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "models/qwen3-0.6b"
ENV = ROOT / "environment.json"


def read_rows(path, count):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if len(rows) != count or any(
        not {"messages", "group", "receipt", "mode"}.issubset(row) for row in rows
    ):
        raise ValueError(f"Expected {count} App records in {path}")
    return rows


def prompt(feature, context):
    size = feature["prefix_tokens"]
    return feature["input_ids"][:size], min(2048, context - size)


def padded_prompts(features, context, pad_id):
    prompts = [prompt(feature, context) for feature in features]
    width = max(len(ids) for ids, _ in prompts)
    limit = min(limit for _, limit in prompts)
    if limit <= 0:
        raise ValueError("No generation space left in context")
    inputs, masks = [], []
    for ids, _ in prompts:
        padding = width - len(ids)
        inputs.append([pad_id] * padding + ids)
        masks.append([0] * padding + [1] * len(ids))
    return inputs, masks, limit


def run(args, report, save):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model
    from transformers import AutoModelForCausalLM, set_seed

    config = PilotConfig.model_validate_json((ROOT / "configs/t15-pilot-v1.json").read_bytes())
    set_seed(config.seed)
    train = read_rows(args.data / "train.jsonl", config.gradient_accumulation_steps)
    validation = read_rows(args.data / "validation.jsonl", 4)
    if {r["group"] for r in train} & {r["group"] for r in validation}:
        raise ValueError("App group appears in both splits")
    pins = json.loads(ENV.read_text())["student"]
    for name, key in [("model.safetensors", "model_safetensors_sha256"),
                      ("config.json", "config_sha256")]:
        if _file_sha(MODEL / name) != pins[key]:
            raise ValueError(f"Hash mismatch for {name}")
    tokenizer, info = load_pinned_tokenizer(MODEL, ENV)
    context = config.max_context_tokens

    def features(rows):
        return [mask_assistant_answer(tokenizer, row["messages"], context) for row in rows]

    training, evaluation = features(train), features(validation)
    report.update(gpu=torch.cuda.get_device_name(), tokenizer=info, config=config.model_dump(),
                  weights_sha256=pins["model_safetensors_sha256"], losses=[])
    save("training")

    def base():
        return AutoModelForCausalLM.from_pretrained(
            MODEL, local_files_only=True, trust_remote_code=False, use_safetensors=True,
            torch_dtype=torch.float16).cuda()

    adapter = LoraConfig(task_type="CAUSAL_LM", r=config.rank, lora_alpha=2 * config.rank,
                         lora_dropout=0.05, target_modules=["q_proj", "k_proj", "v_proj",
                         "o_proj", "gate_proj", "up_proj", "down_proj"])
    model = get_peft_model(base(), adapter)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=config.learning_rate)
    scaler = torch.amp.GradScaler("cuda", init_scale=128)

    def loss(row):
        batch = {key: torch.tensor([row[key]], device="cuda")
                 for key in ("input_ids", "attention_mask", "labels")}
        with torch.autocast("cuda", dtype=torch.float16):
            value = model(**batch, use_cache=False).loss
        if not math.isfinite(value.item()):
            raise ValueError("Non-finite loss")
        return value

    @torch.no_grad()
    def evaluate():
        model.eval()
        return sum(loss(row).item() for row in evaluation) / len(evaluation)

    report["validation_loss_before"] = evaluate()
    for _ in range(args.steps):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        total = 0
        for row in training:
            value = loss(row) / len(training)
            total += value.item()
            scaler.scale(value).backward()
        scaler.unscale_(optimizer)
        norm = torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
        scaler.step(optimizer)
        scaler.update()
        report["losses"].append({"loss": total, "gradient_norm": norm.item()})
        save("training")
    report["validation_loss_after"] = evaluate()
    report["peak_training_bytes"] = torch.cuda.max_memory_allocated()
    path = args.output / "adapter"
    model.save_pretrained(path, safe_serialization=True)
    del model, optimizer, params, value
    torch.cuda.empty_cache()
    save("reloading")
    model = PeftModel.from_pretrained(base(), str(path), local_files_only=True).eval()
    if args.batch_generate:
        model = model.merge_and_unload(safe_merge=True).eval()
    batch_size = len(validation) if args.batch_generate else 1
    report["generation_batch_size"] = batch_size
    report["generated"] = 0
    save("generating")
    with torch.inference_mode(), (args.output / "predictions.jsonl").open("x", encoding="utf-8") as out:
        for start in range(0, len(validation), batch_size):
            rows = validation[start:start + batch_size]
            ids, masks, limit = padded_prompts(
                evaluation[start:start + batch_size], context, tokenizer.pad_token_id)
            inputs = torch.tensor(ids, device="cuda")
            result = model.generate(input_ids=inputs, attention_mask=torch.tensor(masks, device="cuda"),
                                    do_sample=False, num_beams=1, max_new_tokens=limit,
                                    pad_token_id=tokenizer.pad_token_id, use_cache=True)
            for row, tokens in zip(rows, result[:, inputs.shape[1]:], strict=True):
                raw = tokenizer.decode(tokens, skip_special_tokens=True,
                                       clean_up_tokenization_spaces=False)
                out.write(json.dumps({"receipt": row["receipt"], "prediction": raw},
                                     ensure_ascii=False) + "\n")
                out.flush()
                report["generated"] += 1
                save("generating")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=1)
    parser.add_argument("--batch-generate", action="store_true",
                        help="Merge the reloaded adapter and generate all four prompts together")
    args = parser.parse_args()
    if args.steps < 1:
        parser.error("--steps must be positive")
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = {"scope": "app_smoke_only", "steps": args.steps}

    def save(status):
        report.update(status=status, elapsed_seconds=time.monotonic() - started)
        temp = args.output / "metrics.tmp"
        temp.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
        temp.replace(args.output / "metrics.json")
        print(status, report.get("generated", len(report.get("losses", []))), flush=True)

    save("preflight")
    try:
        run(args, report, save)
    except Exception as error:
        report["error"] = str(error)
        save("failed")
        raise
    save("completed")


if __name__ == "__main__":
    main()
