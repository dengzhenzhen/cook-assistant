"""CPU-only Qwen3.5 text load, LoRA injection and forward engineering smoke.

This deliberately creates no optimizer, calls no backward, and consumes no Gold.
"""

import argparse
import json
import math
import resource
import time
from pathlib import Path

import torch
import transformers
from peft import __version__ as peft_version
from peft import get_peft_model
from trl import __version__ as trl_version

from recipe_distillation.pilot_training import PilotConfig, trainer_configuration
from recipe_distillation.t23_training import (
    load_qwen35_text_model,
    load_qwen35_text_tokenizer,
    mask_qwen35_answer,
    verify_qwen35_text_files,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--pilot-config", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("T23 engineering smoke report is immutable")
    started = time.monotonic()
    model_info = verify_qwen35_text_files(args.model_dir, args.profile)
    tokenizer, _ = load_qwen35_text_tokenizer(args.model_dir, args.profile)
    model = load_qwen35_text_model(args.model_dir, model_info, torch)
    load_seconds = time.monotonic() - started
    config = PilotConfig.model_validate_json(args.pilot_config.read_text(encoding="utf-8"))
    _, adapter = trainer_configuration(
        config, args.output.parent / "config_only", fp16=False,
        target_modules=tuple(model_info["lora_target_modules"]),
    )
    model = get_peft_model(model, adapter)
    model.eval()
    messages = [
        {"role": "system", "content": "只输出 JSON"},
        {"role": "user", "content": "鸡蛋2个"},
        {"role": "assistant", "content": '{"status":"success"}'},
    ]
    masked = mask_qwen35_answer(tokenizer, messages, config.max_context_tokens)
    token_ids = torch.tensor([masked["input_ids"]])
    labels = torch.tensor([masked["labels"]])
    with torch.no_grad():
        output = model(input_ids=token_ids, attention_mask=torch.ones_like(token_ids),
                       labels=labels)
    loss = float(output.loss)
    if not math.isfinite(loss) or tuple(output.logits.shape[:2]) != tuple(token_ids.shape):
        raise ValueError("T23 PEFT CPU forward produced invalid loss or output shape")
    report = {
        "scope": "CPU_LOAD_PEFT_FORWARD_ONLY_NO_OPTIMIZER_NO_TRAINING",
        "model_revision": model_info["revision"],
        "model_loader": model_info["loader"],
        "model_files": model_info["files"],
        "weight_counts": model_info["weight_counts"],
        "transformers": transformers.__version__,
        "peft": peft_version,
        "trl": trl_version,
        "load_seconds": round(load_seconds, 3),
        "lora_targets": model_info["lora_target_modules"],
        "trainable_parameters": sum(p.numel() for p in model.parameters() if p.requires_grad),
        "input_tokens": token_ids.shape[-1],
        "answer_tokens_with_eos": masked["answer_tokens_with_eos"],
        "masked_tail_tokens": masked["masked_template_tail_tokens"],
        "loss": loss,
        "logits_shape": list(output.logits.shape),
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "unverified": ["real optimizer steps", "GPU memory and throughput",
                       "adapter save/reload", "Gold quality", "training resume"],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps({"scope": report["scope"], "output": str(args.output)},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
