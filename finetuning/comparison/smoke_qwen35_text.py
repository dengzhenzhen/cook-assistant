"""Offline, pinned Qwen3.5-0.8B native text-only load and two-token engineering smoke."""

import argparse
import hashlib
import json
import resource
import time
from pathlib import Path


def file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=Path(
        "finetuning/configs/t23-qwen3.5-0.8b-profile.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("T23 smoke report already exists")
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    if (profile["repo"] != "Qwen/Qwen3.5-0.8B" or
            profile["revision"] != "2fc06364715b967f1860aea9cf38778875588b17"):
        parser.error("T23 model revision differs from T02 pin")
    required = {"config.json": "config_sha256", "LICENSE": "license_sha256",
                "tokenizer_config.json": "tokenizer_config_sha256",
                "chat_template.jinja": "chat_template_sha256",
                "model.safetensors-00001-of-00001.safetensors": "model_safetensors_sha256"}
    for name, field in required.items():
        if file_sha(args.model_dir / name) != profile[field]:
            parser.error(f"T23 pinned artifact hash mismatch: {name}")
    config = json.loads((args.model_dir / "config.json").read_text(encoding="utf-8"))
    if (config["model_type"] != "qwen3_5" or
            config["architectures"] != ["Qwen3_5ForConditionalGeneration"] or
            config["text_config"]["model_type"] != "qwen3_5_text"):
        parser.error("T23 checkpoint architecture differs from pinned text path")

    import torch
    import transformers
    from transformers import AutoTokenizer, Qwen3_5ForCausalLM, Qwen3_5TextConfig

    if transformers.__version__ != "5.3.0":
        parser.error("T23 comparison environment version mismatch")
    started = time.monotonic()
    text_config = Qwen3_5TextConfig.from_dict(config["text_config"])
    model, load = Qwen3_5ForCausalLM.from_pretrained(
        args.model_dir, config=text_config, local_files_only=True,
        trust_remote_code=False, dtype=torch.float32, output_loading_info=True,
        low_cpu_mem_usage=True)
    if load.get("missing_keys") or load.get("unexpected_keys") or hasattr(model, "visual"):
        parser.error("T23 language model weights did not map exactly or vision was loaded")
    tokenizer = AutoTokenizer.from_pretrained(args.model_dir, local_files_only=True,
                                               trust_remote_code=False)
    if hashlib.sha256(tokenizer.chat_template.encode()).hexdigest() != profile[
            "chat_template_sha256"]:
        parser.error("T23 loaded template differs from pinned file")
    chat = [{"role": "user", "content": "只回答“好”。"}]
    encoded = tokenizer.apply_chat_template(chat, tokenize=True,
                                             add_generation_prompt=True, return_tensors="pt")
    input_ids = encoded["input_ids"]
    prompt = tokenizer.decode(input_ids[0], skip_special_tokens=False)
    model.eval()
    with torch.inference_mode():
        output = model.generate(input_ids, max_new_tokens=2, do_sample=False,
                                pad_token_id=tokenizer.eos_token_id)
    generated = tokenizer.decode(output[0, input_ids.shape[-1]:], skip_special_tokens=True)
    if "<think>" in generated or "</think>" in generated:
        parser.error("T23 text-only non-thinking smoke emitted reasoning markers")
    result = {"status": "ENGINEERING_SMOKE_ONLY_NOT_GOLD_QUALITY",
              "model": profile["repo"], "revision": profile["revision"],
              "transformers": transformers.__version__, "torch": torch.__version__,
              "text_class": type(model).__name__, "vision_component_loaded": False,
              "missing_weight_keys": 0, "unexpected_weight_keys": 0,
              "parameter_count": sum(value.numel() for value in model.parameters()),
              "prompt_tokens": input_ids.shape[-1],
              "prompt_contains_empty_think_block": "<think>\n\n</think>" in prompt,
              "generated_token_ids": output[0, input_ids.shape[-1]:].tolist(),
              "generated_text": generated, "seconds": round(time.monotonic() - started, 3),
              "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "profile_sha256": file_sha(args.profile),
              "model_safetensors_sha256": profile["model_safetensors_sha256"],
              "tokenizer_config_sha256": profile["tokenizer_config_sha256"],
              "chat_template_sha256": profile["chat_template_sha256"],
              "no_training_or_paid_api": True}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
