import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import export_app_qwen35 as export  # noqa: E402


def test_text_replacement_preserves_other_branches_and_tied_head():
    import torch

    key = export.PREFIX + "embed_tokens.weight"
    original = {key: torch.zeros(2), "model.visual.x": torch.ones(1), "mtp.x": torch.ones(2)}
    merged = {"model.embed_tokens.weight": torch.ones(2), "lm_head.weight": torch.ones(2)}
    result = export.exported_weights(original, merged)
    assert torch.equal(result[key], torch.ones(2))
    assert result["model.visual.x"] is original["model.visual.x"] and result["mtp.x"] is original["mtp.x"]
    for change in ({"lm_head.weight": torch.zeros(2)}, {"model.bad": torch.ones(1)},
                   {k: torch.ones(3) for k in merged}, {k: torch.tensor([1, float("inf")]) for k in merged}):
        with pytest.raises(ValueError):
            export.exported_weights(original, {**merged, **change})


def test_prompt_roundtrip_uses_only_native_system_and_user(tmp_path):
    import json

    from compare_app_qwen35_merge import prompts

    class Tokenizer:
        def apply_chat_template(self, chat, *, tokenize, add_generation_prompt):
            assert len(chat) == 2 and add_generation_prompt
            return [1, 2] if tokenize else "prompt"

        def __call__(self, text, *, add_special_tokens):
            assert text == "prompt" and not add_special_tokens
            return {"input_ids": [1, 2]}

    path = tmp_path / "input"
    chat = [dict(role=r, content="test") for r in ("system", "user", "assistant")]
    rows = [dict(receipt=str(i), messages=chat[:i]) for i in (2, 3)]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert prompts(path, Tokenizer()) == [
        dict(receipt=str(i), prompt="prompt", token_ids=[1, 2]) for i in (2, 3)]
    path.write_text(path.read_text() * 2)
    with pytest.raises(ValueError, match="duplicate"):
        prompts(path, Tokenizer())
