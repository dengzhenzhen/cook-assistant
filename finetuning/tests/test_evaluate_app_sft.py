import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import evaluate_app_sft as target  # noqa: E402


def test_resume(tmp_path):
    rows = [dict(receipt=f"{i:064x}", name="汤", messages=[dict(content="{}")]) for i in range(16)]
    out = tmp_path / "eval"
    calls = []

    def generate(side, batch):
        if len(calls) == 4:
            raise RuntimeError("interrupted")
        calls.append(side)
        return ["{}"] * len(batch)

    binding = dict(batch_size=6)
    with pytest.raises(RuntimeError):
        target.compare(rows, out, binding, False, generate)
    assert calls == ["base"] * 3 + ["adapter"]
    with pytest.raises(ValueError, match="binding"):
        target.compare(rows, out, dict(batch_size=4), True, generate)
    calls.clear()
    counts = target.compare(rows, out, binding, True, generate)
    assert calls == ["adapter"] * 2
    assert all(side["json"] == 16 and side["parse_result"] == 0 for side in counts.values())
    with pytest.raises(ValueError, match="receipt"):
        target.compare(rows[::-1], out, binding, True, generate)


def test_adapter():
    torch = pytest.importorskip("torch")
    binding = dict(manifest="test")
    weights = {"q": torch.ones(1)}
    checkpoint = dict(binding=binding, step=250, history=list(range(250)), adapter=weights)
    metrics = dict(checkpoint, status="completed", validation_count=16)
    target.verify_adapter(checkpoint, weights, binding, metrics)
    with pytest.raises(ValueError, match="Adapter"):
        target.verify_adapter(checkpoint, {"q": torch.zeros(1)}, binding, metrics)
    with pytest.raises(ValueError):
        target.verify_adapter(checkpoint, weights, {}, metrics)


def test_expanded_adapter_requires_manifest_step_count_and_contiguous_history():
    import torch

    binding = dict(manifest="expanded", expanded_pack=True, steps=251)
    weights = {"q": torch.ones(1)}
    history = [{"step": n} for n in range(1, 252)]
    checkpoint = dict(binding=binding, step=251, history=history, adapter=weights)
    metrics = dict(checkpoint, steps=251, train_count=2008, status="completed", validation_count=16)
    target.verify_adapter(checkpoint, weights, binding, metrics)
    for bad in (dict(metrics, train_count=2000), dict(metrics, steps=250), dict(metrics, step=250)):
        with pytest.raises(ValueError):
            target.verify_adapter(checkpoint, weights, binding, bad)
    with pytest.raises(ValueError):
        target.verify_adapter(dict(checkpoint, step=250, history=history[:-1]), weights, binding, metrics)
    history[3]["step"] = 2
    with pytest.raises(ValueError):
        target.verify_adapter(checkpoint, weights, binding, metrics)
