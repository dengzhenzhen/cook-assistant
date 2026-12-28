"""Train one offline App engineering epoch. No production or gold eligibility."""

import argparse
import fcntl
import hashlib
import json
import math
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from run_app_smoke import ENV, MODEL, ROOT, padded_prompts, read_rows

from recipe_distillation.pilot_training import PilotConfig, _file_sha, mask_assistant_answer
from recipe_distillation.split_pack import load_pinned_tokenizer
from recipe_distillation.t23_training import (
    LORA_TARGET_MODULES,
    load_qwen35_text_model,
    load_qwen35_text_tokenizer,
    mask_qwen35_answer,
    verify_qwen35_text_files,
)

Q35_MODEL = ROOT / "models/qwen3.5-0.8b"
Q35_PROFILE = ROOT / "configs/t23-qwen3.5-0.8b-profile.json"
Q35_TOKENIZER = "5f9e4d4901a92b997e463c1f46055088b6cca5ca61a6522d1b9f64c4bb81cb42"
PACK = "86aa39ebcbd55b6e38cde1598f459fadae4d5e82788ee6440108fb54029b188c"
BALANCE_PACK = "2ff5fb7f73d8434169291893b65ff47a60ef059022301bc0495b9ab7f2bc3f9c"
EXPANDED_PACK = "175bd2d45c3534bc64c8df651a0129db0e88955f1c493df96820e35475efbeb6"
CONFIG = ROOT / "configs/t15-pilot-v1.json"


VALIDATION_SHA = "a2a28419f3ec4b7cee398b2173b760e5bcbe471004935b2a19ee1dc3b0ed9397"
SYSTEM_SHA = "6216d9bf66fddbe714a1ce7e300b45f470ecf2d19ce2185f49a913bd5daf6275"


def split_keys(rows):
    keys = set()
    for row in rows:
        messages = row["messages"]
        if (row.get("scope") != "engineering_only" or row["mode"] != "extract_text"
                or [m["role"] for m in messages] != ["system", "user", "assistant"]
                or hashlib.sha256(messages[0]["content"].encode()).hexdigest() != SYSTEM_SHA):
            raise ValueError("Unexpected expanded App row or system prompt")
        fields = {key: row[key] for key in ("source_id", "source_url", "name", "group")}
        fields.update(text=messages[1]["content"], answer=messages[2]["content"])
        for key, value in fields.items():
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Missing expanded split identity")
            keys.add((key, "".join(value.split()).casefold()))
    return keys


def dataset(directory, expanded_pack=False):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    files = manifest["files"]
    if expanded_pack:
        size = files["train.jsonl"]["count"]
        if (type(size) is not int or size <= 2000 or size % 8
                or files["validation.jsonl"]["count"] != 16
                or files["validation.jsonl"]["sha256"] != VALIDATION_SHA
                or manifest.get("engineering_only") is not True or manifest.get("system_sha256") != SYSTEM_SHA):
            raise ValueError("Expanded pack requires full batches and the original 16 App holdouts")
    splits = []
    receipts = set()
    for name in ("train.jsonl", "validation.jsonl"):
        path = directory / name
        count = files[name]["count"]
        if type(count) is not int or (not expanded_pack and (count != 2000 if name == "train.jsonl" else count < 8)):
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
    if expanded_pack and split_keys(train) & split_keys(validation):
        raise ValueError("Expanded train and validation identities overlap")
    return train, validation


def answer_pair(feature):
    # The token before each supervised label predicts that label, including EOS.
    start = feature["prefix_tokens"]
    end = start + feature["answer_tokens_with_eos"]
    return feature["input_ids"][:end - 1], feature["labels"][start:end]


def check_resume(state, binding, steps):
    if state["binding"] != binding or not 0 < state["step"] <= steps:
        raise ValueError("Checkpoint data, model, configuration or step mismatch")
    if binding.get("expanded_pack") and (
        type(state["step"]) is not int or binding["steps"] != steps
        or (state["step"] % 10 and state["step"] != steps)
        or any(row["step"] != n for n, row in enumerate(state["history"], 1))
    ):
        raise ValueError("Expanded checkpoint step mismatch")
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


class BudgetPause(Exception):
    """An engineering stop, not a completed training run."""


def verify_runtime_policy(policy, config, elapsed, steps=250):
    if policy is None:
        if steps != 250 or elapsed >= config.max_runtime_seconds:
            raise ValueError("Invalid or exhausted legacy Qwen3.5 run budget")
        return
    if (policy["mode"] != "app_qwen35_steps" or policy["steps"] != steps
            or policy["original_seconds"] != config.max_runtime_seconds
            or policy["limit_seconds"] is not None
            or not 0 <= policy["changed_at_elapsed"] <= elapsed
            or policy["changed_at_elapsed"] >= config.max_runtime_seconds
            or datetime.fromisoformat(policy["changed_at_utc"]).utcoffset() is None):
        raise ValueError("Invalid engineering runtime policy")


EXPANDED_STEPS = {EXPANDED_PACK: 392, BALANCE_PACK: 687}


def comparison_manifest(data, expanded):
    digest = _file_sha(data / "manifest.json")
    if digest not in (EXPANDED_STEPS if expanded else {PACK}):
        raise ValueError("Expected fixed App comparison manifest")
    return digest


class Budget:
    def __init__(self, out, binding, config, resume, *, step_based=False):
        steps = EXPANDED_STEPS.get(binding.get("manifest"), 250)
        self.path = out / "budget.json"
        self.binding = binding
        self.config = config
        self.previous = 0.0
        self.peak = 0
        self.exhausted = False
        self.policy = None
        if resume:
            old = json.loads(self.path.read_bytes())
            self.previous = old["elapsed"]
            self.peak = old["peak_bytes"]
            self.policy = old.get("runtime_policy")
            verify_runtime_policy(self.policy, config, self.previous, steps)
            if (old["binding"] != binding or not math.isfinite(self.previous)
                    or (self.policy is not None and not step_based)
                    or self.previous < 0
                    or not 0 <= self.peak < config.max_gpu_memory_bytes or old["exhausted"]):
                raise ValueError("Invalid or exhausted Qwen3.5 run budget")
        if step_based and self.policy is None:
            self.policy = dict(mode="app_qwen35_steps", steps=steps, limit_seconds=None,
                               original_seconds=config.max_runtime_seconds,
                               changed_at_elapsed=self.previous,
                               changed_at_utc=datetime.now(timezone.utc).isoformat())
        self.start = time.monotonic()

    def record(self, memory, *, exhausted=False):
        self.peak = max(memory, self.peak)
        elapsed = self.previous + time.monotonic() - self.start
        exhausted = (self.exhausted or exhausted
                     or (self.policy is None and elapsed >= self.config.max_runtime_seconds)
                     or self.peak >= self.config.max_gpu_memory_bytes)
        self.exhausted = exhausted
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(dict(binding=self.binding, elapsed=elapsed,
                                        peak_bytes=self.peak, exhausted=exhausted,
                                        runtime_policy=self.policy), allow_nan=False))
        temp.replace(self.path)
        return elapsed, exhausted


def check_comparison(data, validation, config, expanded=False):
    comparison_manifest(data, expanded)
    if (len(validation) != 16
            or _file_sha(CONFIG) != "363536135135827b5d9c113ee6d96dc5909c418ce663bab840b800a0ffd229fb"
            or config.seed != 20261120 or _file_sha(Q35_MODEL / "tokenizer.json") != Q35_TOKENIZER):
        raise ValueError("Expected the fixed App comparison pack, configuration and tokenizer")


def run(args, progress):
    if not args.qwen35:
        return train_epoch(args, progress, None)
    config = PilotConfig.model_validate_json(CONFIG.read_bytes())
    manifest = comparison_manifest(args.data, getattr(args, "expanded_pack", False))
    if not args.resume:
        args.output.mkdir(parents=True, exist_ok=False)
    with (args.output / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity = dict(manifest=manifest, config=_file_sha(CONFIG), profile=_file_sha(Q35_PROFILE))
        budget = Budget(args.output, identity, config, args.resume, step_based=True)
        import torch
        memory = torch.cuda.get_device_properties(0).total_memory
        torch.cuda.set_per_process_memory_fraction(min(1.0, config.max_gpu_memory_bytes / memory), 0)
        try:
            train_epoch(args, progress, budget)
        except BudgetPause:
            progress[0]("paused_budget")
        except torch.cuda.OutOfMemoryError:
            budget.record(torch.cuda.max_memory_allocated(), exhausted=True)
            if progress:
                progress[0]("paused_memory")
            progress.clear()
            raise
        finally:
            budget.record(torch.cuda.max_memory_allocated())


def train_epoch(args, progress, budget):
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
    expanded = getattr(args, "expanded_pack", False)
    train, validation = dataset(args.data, expanded)
    random.Random(config.seed).shuffle(train)
    if args.qwen35:
        check_comparison(args.data, validation, config, expanded)
        if len(train) != 8 * EXPANDED_STEPS.get(budget.binding["manifest"], 250):
            raise ValueError("Unexpected Qwen3.5 App training count")
        pins = verify_qwen35_text_files(Q35_MODEL, Q35_PROFILE)
        tokenizer, info = load_qwen35_text_tokenizer(Q35_MODEL, Q35_PROFILE)
        mask = mask_qwen35_answer
    else:
        pins = json.loads(ENV.read_text())["student"]
        for name, key in [("model.safetensors", "model_safetensors_sha256"),
                          ("config.json", "config_sha256")]:
            if _file_sha(MODEL / name) != pins[key]:
                raise ValueError(f"Hash mismatch for {name}")
        tokenizer, info = load_pinned_tokenizer(MODEL, ENV)
        mask = mask_assistant_answer
    context = config.max_context_tokens
    accumulation = config.gradient_accumulation_steps
    steps = len(train) // accumulation
    if (config.epochs, accumulation, context, config.rank, config.learning_rate) != (1, 8, 4096, 16, 1e-4):
        raise ValueError("Unexpected App SFT configuration")
    out = args.output
    checkpoint = out / "checkpoint.pt"
    binding = {"manifest": _file_sha(args.data / "manifest.json"), "config": _file_sha(CONFIG),
               "student": pins}
    if expanded:
        binding.update(expanded_pack=True, steps=steps)
    if args.stop_after is not None and not (0 < args.stop_after < steps and args.stop_after % 10 == 0):
        raise ValueError("--stop-after must be a checkpoint before the final step")
    if args.qwen35:
        binding.update(tokenizer_sha256=Q35_TOKENIZER, dtype="float16", checkpointing=True)
    state = None
    if args.resume:
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
        check_resume(state, binding, steps)
        if args.stop_after is not None and args.stop_after <= state["step"]:
            raise ValueError("--stop-after must exceed the restored step")
        if budget and (expanded or state.get("runtime_policy") is not None) and state.get("runtime_policy") != budget.policy:
            raise ValueError("Checkpoint runtime policy mismatch")
        if budget and (not 0 <= state["elapsed"] <= budget.previous
                       or not 0 <= state["peak_bytes"] <= budget.peak):
            raise ValueError("Budget ledger predates checkpoint")
    elif not args.qwen35:
        out.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    history = state["history"] if state else []
    report = {"scope": "app_engineering_sft", "production_eligible": False,
              "binding": binding, "tokenizer": info, "config": config.model_dump(),
              "gpu": torch.cuda.get_device_name(), "train_count": len(train),
              "validation_count": len(validation), "steps": steps, "history": history,
              "resumed_from": len(history)}

    def check_budget():
        if budget:
            elapsed, exhausted = budget.record(torch.cuda.max_memory_allocated())
            report.update(cumulative_seconds=elapsed, cumulative_peak_bytes=budget.peak,
                          runtime_policy=budget.policy)
            if exhausted:
                raise BudgetPause

    def save(status):
        report.update(status=status, step=len(history), session_seconds=time.monotonic() - started,
                      peak_bytes=torch.cuda.max_memory_allocated())
        temp = out / "metrics.tmp"
        temp.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
        temp.replace(out / "metrics.json")
        print(json.dumps({"status": status, "step": len(history),
                          "latest": history[-1] if history else None}), flush=True)

    def base():
        if args.qwen35:
            return load_qwen35_text_model(Q35_MODEL, pins, torch).cuda()
        return AutoModelForCausalLM.from_pretrained(
            MODEL, local_files_only=True, trust_remote_code=False, use_safetensors=True,
            torch_dtype=torch.float16, attn_implementation="sdpa").cuda()

    def features(rows):
        return [mask(tokenizer, row["messages"], context) for row in rows]

    progress.append(save)
    save("tokenizing")
    check_budget()
    training, evaluation = features(train), features(validation)
    check_budget()
    adapter = LoraConfig(task_type="CAUSAL_LM", r=config.rank, lora_alpha=2 * config.rank,
                         lora_dropout=0.05, target_modules=list(LORA_TARGET_MODULES) if args.qwen35 else ["q_proj", "k_proj", "v_proj",
                         "o_proj", "gate_proj", "up_proj", "down_proj"])
    model = get_peft_model(base(), adapter)
    force = args.gradient_checkpointing or args.qwen35
    report["gradient_checkpointing_policy"] = "forced" if force else "auto"
    report["gradient_checkpointing"] = configure_checkpointing(
        model, torch.cuda.get_device_properties(0).total_memory, force
    )
    params = [p for p in model.parameters() if p.requires_grad]
    report["trainable_parameters"] = sum(p.numel() for p in params)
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
        total = 0.0
        for row in evaluation:
            check_budget()
            total += loss(row).item()
        value = total / len(evaluation)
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

    def checkpoint_step():
        temp = out / "checkpoint.tmp"
        extras = {}
        if budget:
            elapsed, _ = budget.record(torch.cuda.max_memory_allocated())
            extras.update(elapsed=elapsed, peak_bytes=budget.peak, runtime_policy=budget.policy)
        torch.save({"binding": binding, "step": len(history), "history": history,
                    "before": report["validation_loss_before"],
                    "adapter": get_peft_model_state_dict(model, save_embedding_layers=False),
                    "optimizer": optimizer.state_dict(), "scaler": scaler.state_dict(),
                    "cpu_rng": torch.get_rng_state(), "cuda_rng": torch.cuda.get_rng_state(),
                    **extras}, temp)
        temp.replace(checkpoint)

    model.train()
    save("training")
    while len(history) < steps:
        step = len(history) + 1
        begin = time.monotonic()
        batch = training[(step - 1) * accumulation:step * accumulation]
        total = torch.zeros((), device="cuda")
        optimizer.zero_grad(set_to_none=True)
        try:
            for row in batch:
                check_budget()
                value = loss(row) / accumulation
                total += value.detach()
                scaler.scale(value).backward()
            check_budget()
        except BudgetPause:
            if history:
                checkpoint_step()
            raise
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
            checkpoint_step()
            if args.stop_after == step:
                check_budget()
                save("paused_at_checkpoint")
                return
        save("training")

    check_budget()
    save("evaluating_adapter")
    report["validation_loss_after"] = evaluate()
    check_budget()
    path = out / "adapter"
    model.save_pretrained(path, safe_serialization=True)
    del model, params
    optimizer = None
    torch.cuda.empty_cache()
    save("generating")
    model = PeftModel.from_pretrained(base(), str(path), local_files_only=True).eval()
    model = model.merge_and_unload(safe_merge=True).eval()
    check_budget()
    ids, masks, limit = padded_prompts(evaluation[:4], context, tokenizer.pad_token_id)
    inputs = torch.tensor(ids, device="cuda")
    with torch.inference_mode():
        generated = model.generate(input_ids=inputs, attention_mask=torch.tensor(masks, device="cuda"),
                                   do_sample=False, num_beams=1, max_new_tokens=limit,
                                   pad_token_id=tokenizer.pad_token_id, use_cache=True)
    check_budget()
    texts = tokenizer.batch_decode(generated[:, inputs.shape[1]:], skip_special_tokens=True,
                                   clean_up_tokenization_spaces=False)
    write_jsonl(out / "validation.jsonl", validation[:4])
    write_jsonl(out / "predictions.jsonl", [
        {"receipt": row["receipt"], "prediction": text}
        for row, text in zip(validation[:4], texts, strict=True)])
    report["generated"] = len(texts)
    check_budget()
    save("completed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true", help="Restore output/checkpoint.pt")
    parser.add_argument("--gradient-checkpointing", action="store_true",
                        help="Force activation recomputation even on GPUs with >=20 GiB; "
                             "repeat on resume to keep forcing it")
    parser.add_argument("--qwen35", action="store_true", help="Engineering only: pinned Qwen3.5-0.8B text model")
    parser.add_argument("--expanded-pack", action="store_true", help="Enable expanded pack (Qwen3.5 requires the pinned 3136 or 5496 rows)")
    parser.add_argument("--stop-after", type=int,
                        help="Pause after an absolute checkpoint step, e.g. 10")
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
