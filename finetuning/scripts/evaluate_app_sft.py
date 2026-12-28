"""Compare greedy base and merged LoRA predictions on all 16 engineering holdouts."""

import argparse
import json
import os
from pathlib import Path

from run_app_sft import CONFIG, ENV, MODEL, check_resume, dataset, write_jsonl
from run_app_smoke import padded_prompts
from score_app_smoke import CHECKS, assess, indexed

from recipe_distillation.pilot_training import _file_sha, mask_assistant_answer
from recipe_distillation.split_pack import load_pinned_tokenizer


def verify_adapter(checkpoint, weights, binding, metrics):
    import torch

    expanded = binding.get("expanded_pack", False)
    steps = binding["steps"] if expanded else 250
    check_resume(checkpoint, binding, steps)
    if expanded and (steps <= 250 or metrics["steps"] != steps or metrics["train_count"] != steps * 8):
        raise ValueError("Expanded training count mismatch")
    if (
        metrics["binding"] != binding
        or metrics["status"] != "completed"
        or metrics["step"] != steps
        or checkpoint["step"] != steps
        or metrics["history"] != checkpoint["history"]
        or metrics["validation_count"] != 16
    ):
        raise ValueError("Training incomplete or mismatched")
    saved = checkpoint["adapter"]
    if (
        not saved
        or saved.keys() != weights.keys()
        or any(
            value.dtype != weights[k].dtype or not torch.equal(value, weights[k])
            for k, value in saved.items()
        )
    ):
        raise ValueError("Adapter differs from final checkpoint")


def verify(args):
    import torch
    from safetensors.torch import load_file

    train = args.training
    pins = json.loads(ENV.read_bytes())["student"]
    for name, key in (
        ("model.safetensors", "model_safetensors_sha256"),
        ("config.json", "config_sha256"),
    ):
        if _file_sha(MODEL / name) != pins[key]:
            raise ValueError("Base model mismatch")
    binding = dict(
        manifest=_file_sha(args.data / "manifest.json"), config=_file_sha(CONFIG), student=pins
    )
    if getattr(args, "expanded_pack", False):
        rows, _ = dataset(args.data, True)
        binding.update(expanded_pack=True, steps=len(rows) // 8)
    adapter = train / "adapter"
    config = json.loads((adapter / "adapter_config.json").read_bytes())
    if (
        config["peft_type"] != "LORA"
        or config["r"] != 16
        or config["lora_alpha"] != 32
        or config.get("use_rslora")
        or config.get("rank_pattern")
        or config.get("alpha_pattern")
        or set(config["target_modules"])
        != {"q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"}
    ):
        raise ValueError("Unexpected adapter configuration")
    verify_adapter(
        torch.load(train / "checkpoint.pt", weights_only=True, map_location="cpu"),
        load_file(adapter / "adapter_model.safetensors"),
        binding,
        json.loads((train / "metrics.json").read_bytes()),
    )
    return dict(
        training=binding,
        batch_size=args.batch_size,
        context=4096,
        max_new_tokens=2048,
        adapter=_file_sha(adapter / "adapter_model.safetensors"),
        adapter_config=_file_sha(adapter / "adapter_config.json"),
    )


def compare(rows, out, binding, resume, generate):
    receipts = [r["receipt"] for r in rows]
    if len(rows) != 16 or len(set(receipts)) != 16:
        raise ValueError("Expected 16 unique holdouts")
    path = out / "binding.json"
    if resume:
        if json.loads(path.read_bytes()) != binding:
            raise ValueError("Evaluation binding mismatch")
    else:
        out.mkdir(parents=True, exist_ok=False)
        path.write_text(json.dumps(binding), encoding="utf8")
    results = [
        dict(receipt=r["receipt"], teacher=assess(r["messages"][-1]["content"], r["name"]))
        for r in rows
    ]
    for side in ("base", "adapter"):
        file = out / f"{side}.jsonl"
        prior = indexed(file) if file.exists() else {}
        size = binding["batch_size"]
        if list(prior) != receipts[: len(prior)] or (len(prior) != 16 and len(prior) % size):
            raise ValueError("Unexpected receipt order or incomplete batch")
        predictions = list(prior.values())
        for start in range(len(prior), len(rows), size):
            batch = rows[start : start + size]
            for row, text in zip(batch, generate(side, batch), strict=True):
                if not isinstance(text, str):
                    raise ValueError("Invalid prediction")
                predictions.append(dict(receipt=row["receipt"], prediction=text))
            write_jsonl(file, predictions)
            print(side, len(predictions), flush=True)
        for pred, row, result in zip(predictions, rows, results, strict=True):
            result[side] = assess(pred["prediction"], row["name"])
    counts = {
        side: {key: sum(r[side][key] for r in results) for key in CHECKS}
        for side in ("base", "adapter", "teacher")
    }
    report = dict(
        scope="engineering_only", count=len(rows), passed=counts, rows=results, binding=binding
    )
    temp = out / "report.tmp"
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(out / "report.json")
    return counts


def run(args):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM

    _, rows = dataset(args.data, getattr(args, "expanded_pack", False))
    binding = verify(args)
    tokenizer, _ = load_pinned_tokenizer(MODEL, ENV)
    model = None
    merged = False

    @torch.inference_mode()
    def generate(side, batch):
        nonlocal model, merged
        if model is None:
            model = (
                AutoModelForCausalLM.from_pretrained(
                    MODEL,
                    local_files_only=True,
                    trust_remote_code=False,
                    use_safetensors=True,
                    torch_dtype=torch.float16,
                    attn_implementation="sdpa",
                )
                .cuda()
                .eval()
            )
        if side == "adapter" and not merged:
            model = PeftModel.from_pretrained(
                model, str(args.training / "adapter"), local_files_only=True
            ).eval()
            model = model.merge_and_unload(safe_merge=True).eval()
            merged = True
        features = [mask_assistant_answer(tokenizer, row["messages"], 4096) for row in batch]
        ids, masks, limit = padded_prompts(features, 4096, tokenizer.pad_token_id)
        output = model.generate(
            input_ids=torch.tensor(ids, device="cuda"),
            attention_mask=torch.tensor(masks, device="cuda"),
            do_sample=False,
            num_beams=1,
            max_new_tokens=limit,
            pad_token_id=tokenizer.pad_token_id,
            use_cache=True,
        )
        return tokenizer.batch_decode(
            output[:, len(ids[0]) :], skip_special_tokens=True, clean_up_tokenization_spaces=False
        )

    print(json.dumps(compare(rows, args.output, binding, args.resume, generate)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data", "training", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=4, choices=range(1, 17))
    parser.add_argument("--expanded-pack", action="store_true", help="Verify an expanded Qwen3 training pack")
    parser.add_argument("--resume", action="store_true")
    run(parser.parse_args())
