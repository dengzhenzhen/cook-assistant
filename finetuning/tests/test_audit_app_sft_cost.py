import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_app_sft_cost as audit  # noqa: E402


def fixture():
    src = dict(source_id="a", text="炒鸡蛋")
    body = json.dumps(audit.payload(src["text"]), ensure_ascii=False)
    ref = dict(
        source=src,
        request_sha256=audit.sha(body),
        endpoint=audit.URL,
        model="deepseek-flash",
        engineering_only=True,
        reserved_micro_cny=((len(body.encode()) + 512 + 10000) * 22 + 9) // 10,
        started="2026-12-17T08:59:59+08:00",
    )
    usage = dict(
        prompt_tokens=3,
        prompt_cache_hit_tokens=2,
        prompt_cache_miss_tokens=1,
        completion_tokens=3,
        total_tokens=6,
    )
    response = dict(
        id="a", model=ref["model"], usage=usage, choices=[dict(message=dict(content="{}"))]
    )
    record = dict(
        ref,
        finished="2026-12-17T09:00:01+08:00",
        response=response,
        usage=usage,
        status=200,
        usage_known=True,
        cost_micro_cny=27,
        accepted=True,
        reason=None,
        answer="{}",
    )
    return ref, record, {"a": src}


def test_cross_peak_and_pending():
    ref, r, s = fixture()
    total, receipts = audit.reconcile([ref], [r], s)
    assert total["known_micro_cny"] == 27 and total["peak_calls"] == 1
    assert list(receipts.values()) == [s["a"]]
    assert audit.reconcile([ref], [], s)[0]["pending_calls"] == 1
    r.update(
        usage=None,
        response=None,
        usage_known=False,
        reason="unknown_usage",
        accepted=False,
        cost_micro_cny=ref["reserved_micro_cny"],
    )
    total, receipts = audit.reconcile([ref], [r], s)
    assert total["unknown_calls"] == 1 and not receipts and "known_micro_cny" not in total


@pytest.mark.parametrize(
    "key",
    ["cost_micro_cny", "reserved_micro_cny", "request_sha256", "usage", "usage_known", "answer"],
)
def test_tampering(key):
    ref, r, s = fixture()
    with pytest.raises(ValueError):
        audit.reconcile([ref], [dict(r, **{key: None})], s)


def test_duplicate():
    ref, r, s = fixture()
    with pytest.raises(ValueError):
        audit.reconcile([ref, ref], [r], s)
    with pytest.raises(ValueError):
        audit.reconcile([ref], [r, r], s)


def test_history(tmp_path):
    history = [dict(step=i) for i in range(1, 251)]
    first = dict(
        binding=dict(manifest="abc"),
        history=history[:10],
        step=10,
        resumed_from=0,
        session_seconds=100,
    )
    last = dict(
        first,
        history=history,
        step=250,
        resumed_from=10,
        status="completed",
        train_count=2000,
        validation_count=16,
        session_seconds=3500,
    )
    (tmp_path / "metrics-before-recompute.json").write_text(json.dumps(first))
    (tmp_path / "metrics.json").write_text(json.dumps(last))
    assert audit.training_cost(tmp_path, "abc")["gpu_hours"] == 1
    with pytest.raises(ValueError):
        audit.training_cost(tmp_path, "other")
    last["history"][0]["loss"] = 99
    (tmp_path / "metrics.json").write_text(json.dumps(last))
    with pytest.raises(ValueError):
        audit.training_cost(tmp_path, "abc")
