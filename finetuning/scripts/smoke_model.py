"""Pinned Qwen3 compatibility smoke: download, short generation, PEFT reload.

No paid API. Weights and adapter output live in ignored local directories.
"""
import argparse
import hashlib
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=Path("finetuning/environment.json"))
    parser.add_argument("--output", type=Path, default=Path("finetuning/artifacts/t02-smoke"))
    parser.add_argument("--model-dir", type=Path, help="reuse a local pinned model directory")
    parser.add_argument("--local-files-only", action="store_true", help="never fetch model files")
    args = parser.parse_args()

    import torch
    from huggingface_hub import snapshot_download
    from peft import LoraConfig, PeftModel, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    manifest = json.loads(args.manifest.read_text())
    student = manifest["student"]
    model_dir = args.model_dir or Path(snapshot_download(
        repo_id=student["repo"], revision=student["revision"],
        local_dir="finetuning/models/qwen3-0.6b",
        local_files_only=args.local_files_only,
    ))
    if not model_dir.is_dir():
        parser.error(f"model directory does not exist: {model_dir}")
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    template = tokenizer.chat_template
    template_hash = hashlib.sha256(template.encode()).hexdigest()
    if template_hash != student["chat_template_sha256"]:
        raise RuntimeError("chat template differs from pinned manifest")
    for filename, key in [("config.json", "config_sha256"),
                          ("tokenizer_config.json", "tokenizer_config_sha256"),
                          ("model.safetensors", "model_safetensors_sha256")]:
        actual = hashlib.sha256((model_dir / filename).read_bytes()).hexdigest()
        if actual != student[key]:
            raise RuntimeError(f"{filename} differs from pinned manifest")
    prompt = tokenizer.apply_chat_template(
        [{"role": "user", "content": 'Return only this JSON object: {"ok": true}'}],
        tokenize=False, add_generation_prompt=True, enable_thinking=False,
    )
    if "<think>\n\n</think>" not in prompt:
        raise RuntimeError("non-thinking template switch was not applied")
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "prompt.txt").write_text(prompt)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    model = AutoModelForCausalLM.from_pretrained(
        model_dir, torch_dtype=dtype, local_files_only=True,
    ).to(device).eval()
    inputs = tokenizer(prompt, return_tensors="pt").to(device)
    torch.manual_seed(7)
    with torch.no_grad():
        output = model.generate(
            **inputs, max_new_tokens=32, do_sample=True,
            temperature=0.7, top_p=0.8, top_k=20,
        )
    answer = tokenizer.decode(output[0][inputs.input_ids.shape[1]:], skip_special_tokens=True).strip()
    try:
        parsed = json.loads(answer)
        json_ok = isinstance(parsed, dict)
    except json.JSONDecodeError:
        json_ok = False

    adapter = get_peft_model(model, LoraConfig(
        r=2, lora_alpha=4, target_modules=["q_proj", "v_proj"],
        task_type="CAUSAL_LM",
    ))
    adapter.save_pretrained(args.output / "adapter")
    trainable_parameters = sum(p.numel() for p in adapter.parameters() if p.requires_grad)
    del adapter, model
    if device == "cuda":
        torch.cuda.empty_cache()
    base = AutoModelForCausalLM.from_pretrained(
        model_dir, torch_dtype=dtype, local_files_only=True,
    ).to(device)
    reloaded = PeftModel.from_pretrained(base, args.output / "adapter", is_trainable=False)
    reloaded.eval()
    torch.manual_seed(7)
    with torch.no_grad():
        reload_output = reloaded.generate(
            **inputs, max_new_tokens=32, do_sample=True,
            temperature=0.7, top_p=0.8, top_k=20,
        )
    reload_answer = tokenizer.decode(
        reload_output[0][inputs.input_ids.shape[1]:], skip_special_tokens=True,
    ).strip()
    try:
        reload_json_ok = isinstance(json.loads(reload_answer), dict)
    except json.JSONDecodeError:
        reload_json_ok = False
    report = {
        "model_repo": student["repo"], "revision": student["revision"],
        "chat_template_sha256": template_hash,
        "non_thinking_template": True, "device": device,
        "torch_version": torch.__version__, "cuda_runtime": torch.version.cuda,
        "short_output": answer, "short_output_json_object": json_ok,
        "adapter_saved_and_reloaded": True,
        "adapter_reloaded_output": reload_answer,
        "adapter_reloaded_json_object": reload_json_ok,
        "adapter_trainable_parameters": trainable_parameters,
        "status": "PASS" if json_ok and reload_json_ok else "PARTIAL_JSON_OUTPUT",
    }
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not json_ok or not reload_json_ok:
        raise SystemExit("base or reloaded adapter response was not a JSON object")


if __name__ == "__main__":
    main()
