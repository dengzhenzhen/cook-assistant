"""CPU-only expanded Qwen3.5 HF export for engineering conversion tests. No release."""

import argparse
import json
import os
import shutil
from pathlib import Path

from evaluate_app_qwen35_checkpoint import (
    Q35_MODEL,
    ROOT,
    _file_sha,
    load_qwen35_text_model,
    merge,
    verified_checkpoint,
)

from recipe_distillation.t23_training import verify_text_weight_index

SHARD = "model.safetensors-00001-of-00001.safetensors"
PREFIX = "model.language_model."
AUXILIARY = ("config.json", "tokenizer.json", "tokenizer_config.json", "chat_template.jinja",
             "vocab.json", "merges.txt", "LICENSE", "model.safetensors.index.json")


def exported_weights(original, merged):
    import torch

    if not torch.equal(merged["lm_head.weight"], merged["model.embed_tokens.weight"]):
        raise ValueError("Untied output projection cannot use this checkpoint layout")
    text = {PREFIX + k.removeprefix("model."): t for k, t in merged.items() if k.startswith("model.")}
    if len(text) + 1 != len(merged) or set(text) != {k for k in original if k.startswith(PREFIX)}:
        raise ValueError("Unexpected merged text keys")
    for key, tensor in text.items():
        if tensor.shape != original[key].shape or not torch.isfinite(tensor).all():
            raise ValueError("Invalid merged tensor")
    return {**original, **text}


def export(args):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES="")
    import torch
    from safetensors.torch import load_file, save_file

    args.expanded_pack = True
    out = args.output.resolve()
    if any(out.is_relative_to(p.resolve()) for p in (args.model, args.training, args.data)):
        raise ValueError("Expected separate export directory")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    state, metrics, binding, hashes, _, _ = verified_checkpoint(args)
    if metrics["status"] != "completed" or state["step"] != binding["steps"]:
        raise ValueError("Expected the completed expanded engineering checkpoint")
    model = merge(load_qwen35_text_model(args.model, binding["student"], torch),
                  state["adapter"], metrics["trainable_parameters"])
    del state
    folder = out / "merged-hf.pending"
    folder.mkdir()
    for name in AUXILIARY:
        shutil.copyfile(args.model / name, folder / name)
    original = load_file(args.model / SHARD)
    tensors = exported_weights(original, model.state_dict())
    save_file(tensors, folder / SHARD, metadata={"format": "pt"})
    index = folder / "model.safetensors.index.json"
    layout = json.loads(index.read_bytes())
    layout["metadata"]["total_size"] = sum(t.numel() * t.element_size() for t in tensors.values())
    index.write_text(json.dumps(layout, indent=2))
    counts = verify_text_weight_index(folder)
    reloaded = load_file(folder / SHARD)
    if any(not torch.equal(value, reloaded[k]) for k, value in tensors.items()):
        raise ValueError("Merged checkpoint readback failed")
    report = dict(scope="engineering_only", release_eligible=False, completed_step=binding["steps"],
                  training=binding, artifacts=hashes, weight_counts=counts,
                  hf_sha256={p.name: _file_sha(p) for p in folder.iterdir()})
    folder.rename(out / "merged-hf")
    (out / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training", type=Path, default=ROOT / "artifacts/app-expanded-q35-v1")
    parser.add_argument("--data", type=Path, default=ROOT / "data/app-expanded-v1/pack-v1")
    parser.add_argument("--model", type=Path, default=Q35_MODEL)
    parser.add_argument("--output", required=True, type=Path)
    export(parser.parse_args())
