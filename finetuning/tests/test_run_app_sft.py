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


def test_comparison_budget_accumulates_and_stops_across_resume(sft, tmp_path, monkeypatch):
    from types import SimpleNamespace

    config = SimpleNamespace(max_runtime_seconds=3600, max_gpu_memory_bytes=16_000_000_000)
    clock = iter([0.0, 1000.0, 5000.0, 7599.0, 7600.0])
    monkeypatch.setattr(sft["time"], "monotonic", lambda: next(clock))
    budget = sft["Budget"](tmp_path, {}, config, False)
    assert budget.record(100) == (1000, False)
    resumed = sft["Budget"](tmp_path, {}, config, True)
    assert resumed.record(50) == (3599, False)
    assert resumed.peak == 100
    assert resumed.record(100) == (3600, True)
    with pytest.raises(ValueError, match="exhausted"):
        sft["Budget"](tmp_path, {}, config, True)


def test_comparison_budget_binding_and_memory(sft, tmp_path):
    from types import SimpleNamespace

    config = SimpleNamespace(max_runtime_seconds=3600, max_gpu_memory_bytes=16_000_000_000)
    budget = sft["Budget"](tmp_path, {"manifest": "a"}, config, False)
    budget.record(10)
    with pytest.raises(ValueError, match="Invalid"):
        sft["Budget"](tmp_path, {"manifest": "b"}, config, True)
    assert budget.record(config.max_gpu_memory_bytes)[1]
    with pytest.raises(ValueError, match="exhausted"):
        sft["Budget"](tmp_path, {"manifest": "a"}, config, True)


def test_comparison_rejects_unpinned_pack(sft, tmp_path):
    make_data(tmp_path)
    config = sft["PilotConfig"].model_validate_json(sft["CONFIG"].read_bytes())
    with pytest.raises(ValueError, match="fixed App"):
        sft["check_comparison"](tmp_path, [{}] * 16, config)


def test_step_budget_migrates_non_exhausted_legacy_and_continues_past_hour(sft, tmp_path, monkeypatch):
    from types import SimpleNamespace

    config = SimpleNamespace(max_runtime_seconds=3600, max_gpu_memory_bytes=16_000_000_000)
    clock = iter([100.0, 1100.0, 1200.0, 4000.0, 4100.0, 4200.0, 4300.0])
    monkeypatch.setattr(sft["time"], "monotonic", lambda: next(clock))
    prior = sft["Budget"](tmp_path, {}, config, False)
    assert prior.record(100) == (1000, False)
    migrated = sft["Budget"](tmp_path, {}, config, True, step_based=True)
    assert migrated.record(50) == (3800, False)
    assert migrated.policy["original_seconds"] == 3600
    assert migrated.policy["limit_seconds"] is None
    assert migrated.policy["changed_at_elapsed"] == 1000
    resumed = sft["Budget"](tmp_path, {}, config, True, step_based=True)
    assert resumed.policy == migrated.policy
    assert resumed.record(80) == (3900, False)
    assert resumed.peak == 100
    assert resumed.record(config.max_gpu_memory_bytes)[1]
    with pytest.raises(ValueError, match="exhausted"):
        sft["Budget"](tmp_path, {}, config, True, step_based=True)


@pytest.mark.parametrize(("elapsed", "exhausted"), [(3601, False), (3590, True)])
def test_step_budget_does_not_revive_legacy_stops(sft, tmp_path, elapsed, exhausted):
    from types import SimpleNamespace

    config = SimpleNamespace(max_runtime_seconds=3600, max_gpu_memory_bytes=16_000_000_000)
    (tmp_path / "budget.json").write_text(json.dumps(dict(
        binding={}, elapsed=elapsed, peak_bytes=100, exhausted=exhausted,
    )))
    with pytest.raises(ValueError, match="exhausted"):
        sft["Budget"](tmp_path, {}, config, True, step_based=True)


def test_expanded_pack_opt_in_and_holdout_identity(sft, tmp_path, monkeypatch):
    dataset = sft["dataset"]
    system = hashlib.sha256(b"prompt").hexdigest()
    monkeypatch.setitem(dataset.__globals__, "SYSTEM_SHA", system)
    manifest = {"engineering_only": True, "system_sha256": system, "files": {}}

    def write(name, rows):
        raw = "".join(json.dumps(r) + "\n" for r in rows).encode()
        (tmp_path / name).write_bytes(raw)
        manifest["files"][name] = dict(count=len(rows), sha256=hashlib.sha256(raw).hexdigest())
        (tmp_path / "manifest.json").write_text(json.dumps(manifest))

    def row(n):
        return dict(receipt=str(n), group=str(n), source_id=str(n), source_url=str(n), name=str(n),
                    scope="engineering_only", mode="extract_text",
                    messages=[dict(role="system", content="prompt"), dict(role="user", content=str(n)),
                              dict(role="assistant", content="answer" + str(n))])

    train = [row(i) for i in range(2008)]
    holdouts = [row(i) for i in range(2008, 2024)]
    write("validation.jsonl", holdouts)
    write("train.jsonl", train)
    with pytest.raises(ValueError):
        dataset(tmp_path, True)
    monkeypatch.setitem(dataset.__globals__, "VALIDATION_SHA", manifest["files"]["validation.jsonl"]["sha256"])
    assert list(map(len, dataset(tmp_path, True))) == [2008, 16]
    with pytest.raises(ValueError):
        dataset(tmp_path)
    write("train.jsonl", train[:-1])
    with pytest.raises(ValueError):
        dataset(tmp_path, True)
    for field in ("source_id", "source_url", "name", "messages", "receipt", "group"):
        write("train.jsonl", [dict(train[0], **{field: holdouts[0][field]}), *train[1:]])
        with pytest.raises(ValueError):
            dataset(tmp_path, True)
    write("validation.jsonl", holdouts[:-1])
    with pytest.raises(ValueError, match="holdouts"):
        dataset(tmp_path, True)


def test_expanded_qwen35_budget_and_resume_are_bound_to_392_steps(sft, tmp_path):
    config = sft["PilotConfig"].model_validate_json(sft["CONFIG"].read_bytes())
    identity = dict(manifest=sft["EXPANDED_PACK"])
    budget = sft["Budget"](tmp_path, identity, config, False, step_based=True)
    assert budget.policy["steps"] == 392 and budget.policy["limit_seconds"] is None
    budget.start -= 4000
    assert not budget.record(123)[1]
    resumed = sft["Budget"](tmp_path, identity, config, True, step_based=True)
    assert resumed.previous >= 4000 and resumed.peak == 123
    for policy in (None, dict(budget.policy, steps=250)):
        with pytest.raises(ValueError):
            sft["verify_runtime_policy"](policy, config, resumed.previous, 392)
    assert resumed.record(config.max_gpu_memory_bytes)[1]
    with pytest.raises(ValueError, match="exhausted"):
        sft["Budget"](tmp_path, identity, config, True, step_based=True)


def test_qwen35_rejects_wrong_manifest_before_creating_output(sft, tmp_path):
    from types import SimpleNamespace

    make_data(tmp_path)
    args = SimpleNamespace(data=tmp_path, output=tmp_path / "out", qwen35=True, expanded_pack=True)
    with pytest.raises(ValueError, match="manifest"):
        sft["run"](args, [])
    assert not args.output.exists()


def test_balance_pack_policy_and_resume(sft, tmp_path):
    config = sft["PilotConfig"].model_validate_json(sft["CONFIG"].read_bytes())
    identity = dict(manifest=sft["BALANCE_PACK"])
    budget = sft["Budget"](tmp_path, identity, config, False, step_based=True)
    assert budget.policy["steps"] == 687 and budget.policy["limit_seconds"] is None
    budget.record(123)
    resumed = sft["Budget"](tmp_path, identity, config, True, step_based=True)
    assert resumed.policy == budget.policy
    with pytest.raises(ValueError):
        sft["Budget"](tmp_path, dict(manifest=sft["EXPANDED_PACK"]), config, True, step_based=True)
