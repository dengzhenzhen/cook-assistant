"""Compare verified App Qwen3.5 LoRA and reloaded HF export on local JSONL prompts."""

import argparse
import json
import os
from pathlib import Path

from evaluate_app_qwen35 import prediction
from evaluate_app_qwen35_checkpoint import adapt, padded_prompts, verified_checkpoint
from export_app_qwen35 import AUXILIARY, Q35_MODEL, ROOT, SHARD, _file_sha, load_qwen35_text_model
from run_app_sft import write_jsonl
from service.completion_json import strict_completion_json

from recipe_distillation.t23_training import _ids


def prompts(validation, tokenizer):
    rows = []
    seen = set()
    for line in validation.read_bytes().splitlines():
        row = strict_completion_json(line)
        key = row["receipt"]
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError("Invalid or duplicate receipt")
        seen.add(key)
        chat = row["messages"][:2]
        if ([m["role"] for m in chat] != ["system", "user"]
                or any(not isinstance(m["content"], str) or not m["content"].strip() for m in chat)):
            raise ValueError("Expected system and user messages")
        prompt = tokenizer.apply_chat_template(chat, tokenize=False, add_generation_prompt=True)
        ids = _ids(tokenizer.apply_chat_template(chat, tokenize=True, add_generation_prompt=True))
        if not 0 < len(ids) < 4096 or ids != _ids(tokenizer(prompt, add_special_tokens=False)):
            raise ValueError("Invalid prompt length or token mismatch")
        rows.append(dict(receipt=key, prompt=prompt, token_ids=ids))
    if not rows:
        raise ValueError("Empty validation file")
    return rows


def generate(model, rows, tokenizer, path):
    import torch

    model.cuda().eval()
    answers = []
    stats = []
    with torch.inference_mode():
        for start in range(0, len(rows), 4):
            batch = rows[start:start + 4]
            features = [dict(input_ids=r["token_ids"], prefix_tokens=len(r["token_ids"])) for r in batch]
            ids, masks, limit = padded_prompts(features, 4096, tokenizer.pad_token_id)
            output = model.generate(
                input_ids=torch.tensor(ids, device="cuda"),
                attention_mask=torch.tensor(masks, device="cuda"),
                do_sample=False, num_beams=1, max_new_tokens=limit,
                eos_token_id=tokenizer.eos_token_id, pad_token_id=tokenizer.pad_token_id, use_cache=True,
            )
            for row, tokens in zip(batch, output[:, len(ids[0]):].tolist(), strict=True):
                result = prediction(tokens, tokenizer, limit)
                answers.append(dict(receipt=row["receipt"], prediction=result.pop("prediction")))
                stats.append(dict(receipt=row["receipt"], **result))
            write_jsonl(path, answers)
            print(f"{path.stem} {len(answers)}/{len(rows)}", flush=True)
    return answers, stats


def verify_folder(directory, binding, hashes):
    report = strict_completion_json((directory / "report.json").read_bytes())
    folder = directory / "merged-hf"
    expected = report["hf_sha256"]
    if (report["training"] != binding or report["artifacts"] != hashes or report["completed_step"] != binding["steps"]
            or set(expected) != {*AUXILIARY, SHARD} or set(expected) != {p.name for p in folder.iterdir()}
            or any(_file_sha(folder / name) != sha for name, sha in expected.items())):
        raise ValueError("Export binding or hash mismatch")
    return folder, expected


def run(args):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    from transformers import Qwen3_5ForCausalLM, Qwen3_5TextConfig

    args.expanded_pack = True
    out = args.output.resolve()
    if any(out.is_relative_to(p.resolve()) for p in (args.training, args.data, args.export, args.model)):
        raise ValueError("Separate output directory required")
    state, metrics, binding, hashes, tokenizer, _ = verified_checkpoint(args)
    if metrics["status"] != "completed" or state["step"] != binding["steps"]:
        raise ValueError("Expected completed expanded checkpoint")
    folder, hf = verify_folder(args.export, binding, hashes)
    rows = prompts(args.validation, tokenizer)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    write_jsonl(out / "prompts.jsonl", rows)
    adapter = adapt(load_qwen35_text_model(args.model, binding["student"], torch),
                    state["adapter"], metrics["trainable_parameters"])
    del state
    before, a = generate(adapter, rows, tokenizer, out / "adapter.jsonl")
    del adapter
    torch.cuda.empty_cache()
    config = Qwen3_5TextConfig.from_dict(json.loads((folder / "config.json").read_bytes())["text_config"])
    merged, info = Qwen3_5ForCausalLM.from_pretrained(
        folder, config=config, local_files_only=True, trust_remote_code=False, dtype=torch.float16,
        output_loading_info=True, low_cpu_mem_usage=True)
    if info.get("missing_keys") or info.get("unexpected_keys") or info.get("mismatched_keys"):
        raise ValueError("Merged model loading mismatch")
    after, b = generate(merged, rows, tokenizer, out / "merged.jsonl")
    different = [x["receipt"] for x, y in zip(before, after, strict=True) if x != y]
    report = dict(scope="engineering_only", release_eligible=False, training=binding, artifacts=hashes,
                  hf_sha256=hf, validation_sha256=_file_sha(args.validation),
                  files={p.name: _file_sha(p) for p in out.glob("*.jsonl")},
                  batch_size=4, do_sample=False, num_beams=1, max_new_tokens=2048, context=4096,
                  dtype="float16", count=len(rows), equal=len(rows)-len(different),
                  different_receipts=different, adapter=a, merged=b)
    (out / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: report[k] for k in ("count", "equal")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training", type=Path, default=ROOT / "artifacts/app-expanded-q35-v1")
    parser.add_argument("--data", type=Path, default=ROOT / "data/app-expanded-v1/pack-v1")
    parser.add_argument("--model", type=Path, default=Q35_MODEL)
    for name in ("validation", "export", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    run(parser.parse_args())
