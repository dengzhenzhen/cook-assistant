"""Independent pinned Qwen3.5 text-path checks; no optimizer or model load."""

import json
import os
import struct
from pathlib import Path

import pytest

from recipe_distillation.t23_training import (
    LORA_TARGET_MODULES,
    mask_qwen35_answer,
    verify_qwen35_text_files,
)


def _model_dir() -> Path:
    configured = os.environ.get("COOK_DISTILL_T23_MODEL_DIR")
    if not configured:
        pytest.skip("set COOK_DISTILL_T23_MODEL_DIR for pinned 0.8B file checks")
    path = Path(configured)
    assert path.is_dir(), f"fixed Qwen3.5 model directory is absent: {path}"
    return path


def test_actual_pinned_text_files_and_lora_header():
    model_dir = _model_dir()
    profile = Path(__file__).resolve().parents[2] / "configs/t23-qwen3.5-0.8b-profile.json"
    verified = verify_qwen35_text_files(model_dir, profile)
    assert verified["repo"] == "Qwen/Qwen3.5-0.8B"
    assert verified["loader"] == "qwen35_text_transformers_5_3"

    shard = model_dir / "model.safetensors-00001-of-00001.safetensors"
    with shard.open("rb") as stream:
        header_length = struct.unpack("<Q", stream.read(8))[0]
        header = json.loads(stream.read(header_length))
    index = json.loads((model_dir / "model.safetensors.index.json").read_text())
    assert set(index["weight_map"]) == set(header) - {"__metadata__"}
    assert all(any(key.endswith(f".{name}.weight") for key in header)
               for name in LORA_TARGET_MODULES)


def test_actual_qwen35_template_masks_prefix_and_tail():
    model_dir = _model_dir()
    transformers = pytest.importorskip("transformers")
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        model_dir, local_files_only=True, trust_remote_code=False)
    chat = [{"role": "system", "content": "抽取规则"},
            {"role": "user", "content": "原文含 assistant 字样；番茄两个。"},
            {"role": "assistant", "content": '{"name":"番茄炒蛋","quantity":2}'}]
    result = mask_qwen35_answer(tokenizer, chat, 4096)
    prefix = result["prefix_tokens"]
    answer_end = prefix + result["answer_tokens_with_eos"]
    assert result["labels"][:prefix] == [-100] * prefix
    assert result["labels"][prefix:answer_end] == result["input_ids"][prefix:answer_end]
    assert result["labels"][answer_end:] == [-100] * (len(result["input_ids"]) - answer_end)
    assert result["input_ids"][answer_end - 1] == tokenizer.eos_token_id
    assert "<think>\n\n</think>" in tokenizer.decode(result["input_ids"][:prefix])
    with pytest.raises(ValueError, match="length mismatch"):
        mask_qwen35_answer(tokenizer, chat, len(result["input_ids"]) - 1)
