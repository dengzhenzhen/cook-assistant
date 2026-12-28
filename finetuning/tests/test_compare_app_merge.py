import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import compare_app_merge as merge  # noqa: E402


def test_compare_pairs_without_output_leakage():
    refs = [dict(receipt=str(i), name="汤") for i in range(16)]
    before = {r["receipt"]: dict(prediction='{"name":"汤"}') for r in refs}
    after = copy.deepcopy(before)
    after["2"]["prediction"] = "broken"
    report = merge.compare(refs, before, after)
    assert report["different_receipts"] == ["2"]
    assert report["passed"]["premerge"]["json"] == 16
    assert report["passed"]["merged"]["json"] == 15
    assert "broken" not in str(report)
    assert report["rows"][2]["merged_sha256"] == merge.text_hash("broken")
    with pytest.raises(ValueError):
        merge.compare(refs, before, dict(reversed(after.items())))
    with pytest.raises(ValueError):
        merge.compare(refs[:-1], before, after)


def test_reload_requires_exact_finite_tensors():
    torch = pytest.importorskip("torch")
    original = {"w": torch.ones(2)}
    merge.verify_weights(original, original)
    for other in ({}, {"w": torch.ones(2).half()}, {"w": torch.ones(3)}, {"w": torch.zeros(2)}):
        with pytest.raises(ValueError):
            merge.verify_weights(original, other)
    bad = {"w": torch.tensor([float("inf")])}
    with pytest.raises(ValueError):
        merge.verify_weights(bad, bad)


def test_tiny_cpu_lora_safe_merge_and_reload(tmp_path):
    torch = pytest.importorskip("torch")
    peft = pytest.importorskip("peft")
    from transformers import Qwen3Config, Qwen3ForCausalLM

    config = Qwen3Config(
        vocab_size=32,
        hidden_size=16,
        intermediate_size=32,
        num_attention_heads=2,
        num_key_value_heads=1,
        head_dim=8,
        num_hidden_layers=1,
    )
    model = peft.get_peft_model(
        Qwen3ForCausalLM(config),
        peft.LoraConfig(task_type="CAUSAL_LM", r=2, target_modules=["q_proj"]),
    ).eval()
    with torch.no_grad():
        for name, parameter in model.named_parameters():
            if "lora_B" in name:
                parameter.fill_(0.1)
    merged = model.merge_and_unload(safe_merge=True).eval()
    merged.save_pretrained(tmp_path, safe_serialization=True)
    reloaded = Qwen3ForCausalLM.from_pretrained(
        tmp_path, local_files_only=True, use_safetensors=True
    )
    merge.verify_weights(merged.state_dict(), reloaded.state_dict())


def test_reloaded_predictions_are_generated_and_history_is_separate(tmp_path):
    torch = pytest.importorskip("torch")
    from types import SimpleNamespace

    class Model:
        device = "cpu"

        def __init__(self, token):
            self.token = token

        def generate(self, input_ids, **kwargs):
            assert not kwargs["do_sample"] and kwargs["num_beams"] == 1
            return torch.cat([input_ids, torch.full((4, 1), self.token)], dim=1)

    tokenizer = SimpleNamespace(
        pad_token_id=0, batch_decode=lambda ids, **kw: [str(x[0]) for x in ids.tolist()]
    )
    refs = [dict(receipt=f"{i:064x}", name="汤") for i in range(16)]
    batches = [([[1, 2]] * 4, [[1, 1]] * 4, 2048)] * 4
    for name, token in (("before", 3), ("reloaded", 4)):
        merge.generate(Model(token), tokenizer, batches, refs, tmp_path / name)
    first, second = [merge.indexed(tmp_path / name) for name in ("before", "reloaded")]
    assert len(merge.compare(refs, first, second)["different_receipts"]) == 16
    assert merge.historical_agreement(second, second)["equal"] == 16
    assert merge.historical_agreement(second, first)["equal"] == 0
    with pytest.raises(ValueError):
        merge.historical_agreement(second, dict(reversed(first.items())))
