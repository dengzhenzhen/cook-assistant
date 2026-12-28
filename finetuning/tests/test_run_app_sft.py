import hashlib
import json
import runpy
from pathlib import Path

import pytest


@pytest.fixture
def sft(monkeypatch):
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    return runpy.run_path(str(scripts / "run_app_sft.py"))


def make_data(path, problem=None):
    files = {}
    for name, size in [("train.jsonl", 2000), ("validation.jsonl", 8)]:
        rows = [{"receipt": f"{name}-{i}", "group": f"{name}-{i}", "messages": [],
                 "mode": "extract_text"} for i in range(size)]
        if name == "validation.jsonl" and problem in ("receipt", "group"):
            rows[0][problem] = "train.jsonl-0"
        raw = "".join(json.dumps(row) + "\n" for row in rows).encode()
        (path / name).write_bytes(raw)
        files[name] = {"count": size, "sha256": hashlib.sha256(raw).hexdigest()}
    if problem == "count":
        files["validation.jsonl"]["count"] += 1
    if problem == "hash":
        files["train.jsonl"]["sha256"] = "0" * 64
    (path / "manifest.json").write_text(json.dumps({"files": files}))


def test_accept_full_epoch(sft, tmp_path):
    make_data(tmp_path)
    assert list(map(len, sft["dataset"](tmp_path))) == [2000, 8]


@pytest.mark.parametrize("problem", ["receipt", "group", "count", "hash"])
def test_reject_invalid_split(sft, tmp_path, problem):
    make_data(tmp_path, problem)
    with pytest.raises(ValueError):
        sft["dataset"](tmp_path)


def test_resume_is_bound_to_inputs_and_step(sft):
    state = {"binding": {"manifest": "a"}, "step": 1, "history": [{}]}
    sft["check_resume"](state, state["binding"], 250)
    with pytest.raises(ValueError):
        sft["check_resume"](state, {"manifest": "b"}, 250)
    with pytest.raises(ValueError):
        sft["check_resume"](dict(state, step=2), state["binding"], 250)


def test_answer_only_logits_match_masked_causal_loss(sft):
    import torch
    from transformers import Qwen3Config, Qwen3ForCausalLM

    model = Qwen3ForCausalLM(Qwen3Config(vocab_size=32, hidden_size=16, intermediate_size=32,
                                       num_attention_heads=2, num_key_value_heads=1, head_dim=8,
                                       num_hidden_layers=1)).eval()
    feature = {"input_ids": [1, 2, 3, 4, 5, 6], "labels": [-100, -100, -100, 4, 5, -100],
               "prefix_tokens": 3, "answer_tokens_with_eos": 2}
    ids, labels = sft["answer_pair"](feature)
    with torch.no_grad():
        full = model(torch.tensor([feature["input_ids"]]), labels=torch.tensor([feature["labels"]]))
        partial = model(torch.tensor([ids]), logits_to_keep=len(labels))
        loss = torch.nn.functional.cross_entropy(partial.logits[0], torch.tensor(labels))
        torch.testing.assert_close(loss, full.loss)


@pytest.mark.parametrize(("gib", "force", "expected"), [
    (19, False, True), (20, False, False), (22, False, False), (22, True, True),
])
def test_checkpointing_policy(sft, gib, force, expected):
    from unittest.mock import Mock

    model = Mock()
    assert sft["configure_checkpointing"](model, gib * 2**30, force) is expected
    assert model.gradient_checkpointing_enable.call_count == int(expected)


def test_switch_after_legacy_step_ten_preserves_dropout_and_gradients(sft):
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import Qwen3Config, Qwen3ForCausalLM

    state = {"binding": {}, "step": 10, "history": [{"step": i} for i in range(1, 11)]}
    sft["check_resume"](state, {}, 250)
    model = get_peft_model(
        Qwen3ForCausalLM(Qwen3Config(
            vocab_size=32, hidden_size=16, intermediate_size=32, num_attention_heads=2,
            num_key_value_heads=1, head_dim=8, num_hidden_layers=1,
        )),
        LoraConfig(r=2, lora_dropout=0.3, target_modules=["q_proj", "v_proj"]),
    ).train()
    rng = torch.get_rng_state()

    def step(force):
        sft["configure_checkpointing"](model, 22 * 2**30, force)
        torch.set_rng_state(rng)
        model.zero_grad(set_to_none=True)
        with torch.autocast("cpu", dtype=torch.bfloat16):
            output = model(input_ids=torch.tensor([[1, 2, 3, 4]]), use_cache=False)
            loss = output.logits.float().square().mean()
        loss.backward()
        grads = [p.grad.clone() for p in model.parameters() if p.requires_grad]
        assert any(g.abs().sum() > 0 for g in grads)
        return loss.detach(), grads, torch.get_rng_state()

    reference = step(False)
    actual = step(True)
    torch.testing.assert_close(actual, reference, rtol=0, atol=0)
