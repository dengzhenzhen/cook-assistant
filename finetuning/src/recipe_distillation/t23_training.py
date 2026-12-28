"""Pinned Qwen3.5 text-only training compatibility gates for the T15 pilot runner.

The real optimizer remains behind T10/T11/T12/T15 and T23 comparison-budget gates.
"""

from __future__ import annotations

import hashlib
import json
import struct
from collections.abc import Mapping
from pathlib import Path

REPO = "Qwen/Qwen3.5-0.8B"
REVISION = "2fc06364715b967f1860aea9cf38778875588b17"
LOADER = "qwen35_text_transformers_5_3"
FILE_HASHES = {
    "LICENSE": "bbedc3fda3305820b977265f01b8619d87570a6739de3a5582c3464840f1e57a",
    "config.json": "b90b86f35c8e6925ef74ee04d0e758f0a845c83a42089ad82bbaa948de9b4204",
    "tokenizer_config.json": "49e2b6e395f959f077f1e992b338919c0d4a9732fc6e613995e06557f843500c",
    "chat_template.jinja": "273d8e0e683b885071fb17e08d71e5f2a5ddfb5309756181681de4f5a1822d80",
    "model.safetensors-00001-of-00001.safetensors":
        "04b1c301231dd422b8860db31311ab2721511346a32cb1e079c4c4e5f1fe4696",
    "model.safetensors.index.json":
        "d8a08838a613b025eb7952ed9db11696213e57e76a375661ef5c12f9dd5dcf4e",
}
LORA_TARGET_MODULES = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj",
                       "down_proj", "in_proj_qkv", "in_proj_z", "in_proj_b", "in_proj_a",
                       "out_proj")


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_text_weight_index(model_dir: Path) -> dict[str, int]:
    """Match all checkpoint keys to the safetensors header and classify their scope."""
    shard = model_dir / "model.safetensors-00001-of-00001.safetensors"
    index = json.loads((model_dir / "model.safetensors.index.json").read_text())
    weight_map = index.get("weight_map")
    if not isinstance(weight_map, dict) or set(weight_map.values()) != {shard.name}:
        raise ValueError("T23 checkpoint index has unexpected shards")
    with shard.open("rb") as stream:
        header_size = struct.unpack("<Q", stream.read(8))[0]
        if header_size <= 0 or header_size > 100_000_000:
            raise ValueError("T23 safetensors header size is invalid")
        header = json.loads(stream.read(header_size))
    keys = set(header) - {"__metadata__"}
    if keys != set(weight_map):
        raise ValueError("T23 checkpoint index and safetensors header disagree")
    counts = {"text": 0, "visual": 0, "mtp": 0}
    for key in keys:
        if key.startswith("model.language_model."):
            counts["text"] += 1
        elif key.startswith("model.visual."):
            counts["visual"] += 1
        elif key.startswith("mtp."):
            counts["mtp"] += 1
        else:
            raise ValueError("T23 checkpoint has an unclassified weight: " + key)
    if counts != {"text": 320, "visual": 153, "mtp": 15}:
        raise ValueError("T23 text/visual/MTP tensor inventory changed")
    return counts


def verify_qwen35_text_files(model_dir: Path, profile_path: Path) -> dict:
    """Pin checkpoint, license, tokenizer and text architecture before model load."""
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    if (profile.get("profile_version") != "t23-model-1.0" or
            profile.get("repo") != REPO or profile.get("revision") != REVISION or
            profile.get("license") != "apache-2.0" or
            profile.get("architecture") != "Qwen3_5ForConditionalGeneration" or
            profile.get("template_enable_thinking_false") is not False or
            profile.get("compatibility_status") != "locally_verified"):
        raise ValueError("T23 Qwen3.5 text-only profile differs from pinned revision")
    fields = {"LICENSE": "license_sha256", "config.json": "config_sha256",
              "tokenizer_config.json": "tokenizer_config_sha256",
              "chat_template.jinja": "chat_template_sha256",
              "model.safetensors-00001-of-00001.safetensors": "model_safetensors_sha256"}
    for name, field in fields.items():
        if profile.get(field) != FILE_HASHES[name] or _sha(model_dir / name) != FILE_HASHES[name]:
            raise ValueError("T23 pinned Qwen3.5 file changed: " + name)
    if _sha(model_dir / "model.safetensors.index.json") != FILE_HASHES[
            "model.safetensors.index.json"]:
        raise ValueError("T23 pinned Qwen3.5 checkpoint index changed")
    weight_counts = verify_text_weight_index(model_dir)
    config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
    if (config.get("model_type") != "qwen3_5" or
            config.get("architectures") != ["Qwen3_5ForConditionalGeneration"] or
            not isinstance(config.get("text_config"), dict) or
            config["text_config"].get("model_type") != "qwen3_5_text"):
        raise ValueError("T23 checkpoint does not expose the pinned native text architecture")
    return {"repo": REPO, "revision": REVISION, "loader": LOADER,
            "profile_sha256": _sha(profile_path), "files": FILE_HASHES.copy(),
            "weight_counts": weight_counts,
            "lora_target_modules": list(LORA_TARGET_MODULES)}


def load_qwen35_text_tokenizer(model_dir: Path, profile_path: Path):
    model = verify_qwen35_text_files(model_dir, profile_path)
    import transformers
    from transformers import AutoTokenizer

    if transformers.__version__ != "5.3.0":
        raise ValueError("T23 Qwen3.5 tokenizer requires isolated Transformers 5.3.0")
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True,
                                               trust_remote_code=False)
    if hashlib.sha256(tokenizer.chat_template.encode()).hexdigest() != FILE_HASHES[
            "chat_template.jinja"]:
        raise ValueError("T23 loaded Qwen3.5 template differs from pinned text template")
    provenance = {"repo": REPO, "revision": REVISION,
                  "tokenizer_config_sha256": FILE_HASHES["tokenizer_config.json"],
                  "chat_template_sha256": FILE_HASHES["chat_template.jinja"],
                  "text_template_policy": "qwen3_5_default_no_qwen3_thinking_kwarg"}
    del model
    return tokenizer, provenance


def _ids(value: object) -> list[int]:
    if isinstance(value, Mapping):
        value = value.get("input_ids")
    if (isinstance(value, list) and len(value) == 1 and isinstance(value[0], list)):
        value = value[0]
    if not isinstance(value, list) or not all(type(token) is int for token in value):
        raise ValueError("T23 tokenizer did not return a flat token ID sequence")
    return value


def mask_qwen35_answer(tokenizer, chat: list[dict], max_length: int) -> dict:
    """Mask actual Qwen3.5 default-template prefix and tail; never pass Qwen3 kwargs."""
    if ([row.get("role") for row in chat] != ["system", "user", "assistant"] or
            not all(isinstance(row.get("content"), str) for row in chat)):
        raise ValueError("T23 requires system/user/assistant messages")
    prefix = _ids(tokenizer.apply_chat_template(chat[:-1], tokenize=True,
                                                add_generation_prompt=True))
    full = _ids(tokenizer.apply_chat_template(chat, tokenize=True,
                                              add_generation_prompt=False))
    answer = _ids(tokenizer(chat[-1]["content"], add_special_tokens=False))
    eos = tokenizer.eos_token_id
    if (not answer or type(eos) is not int or len(full) > max_length or
            full[:len(prefix)] != prefix or
            full[len(prefix):len(prefix) + len(answer)] != answer or
            full[len(prefix) + len(answer):len(prefix) + len(answer) + 1] != [eos] or
            eos in answer):
        raise ValueError("T23 text template answer boundary, EOS or length mismatch")
    end = len(prefix) + len(answer) + 1
    return {"input_ids": full, "attention_mask": [1] * len(full),
            "labels": [-100] * len(prefix) + full[len(prefix):end] +
                      [-100] * (len(full) - end),
            "prefix_tokens": len(prefix), "answer_tokens_with_eos": len(answer) + 1,
            "masked_template_tail_tokens": len(full) - end}


def load_qwen35_text_model(model_dir: Path, model: dict, torch):
    """Load the full pinned checkpoint into the native text class, without vision."""
    if (model.get("repo") != REPO or model.get("revision") != REVISION or
            model.get("loader") != LOADER or model.get("files") != FILE_HASHES or
            model.get("lora_target_modules") != list(LORA_TARGET_MODULES) or
            model.get("weight_counts") != {"text": 320, "visual": 153, "mtp": 15}):
        raise ValueError("T23 model loader input differs from preflight")
    for name, expected in FILE_HASHES.items():
        if _sha(model_dir / name) != expected:
            raise ValueError("T23 model file changed after preflight: " + name)
    config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
    if (config.get("model_type") != "qwen3_5" or
            config.get("architectures") != ["Qwen3_5ForConditionalGeneration"] or
            config.get("text_config", {}).get("model_type") != "qwen3_5_text"):
        raise ValueError("T23 model architecture changed after preflight")
    import transformers
    from transformers import Qwen3_5ForCausalLM, Qwen3_5TextConfig

    if transformers.__version__ != "5.3.0":
        raise ValueError("T23 model loader needs isolated Transformers 5.3.0")
    text_config = Qwen3_5TextConfig.from_dict(config["text_config"])
    loaded, info = Qwen3_5ForCausalLM.from_pretrained(
        model_dir, config=text_config, local_files_only=True, trust_remote_code=False,
        dtype=torch.float16, output_loading_info=True, low_cpu_mem_usage=True)
    if info.get("missing_keys") or info.get("unexpected_keys") or hasattr(loaded, "visual"):
        raise ValueError("T23 native text weights or vision boundary invalid")
    names = {name.rsplit(".", 1)[-1] for name, module in loaded.named_modules()
             if isinstance(module, torch.nn.Linear)}
    if not set(LORA_TARGET_MODULES) <= names:
        raise ValueError("T23 Qwen3.5 LoRA target modules were not found in text model")
    return loaded
