import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_app_stability as audit  # noqa: E402


def sample():
    refs = [dict(receipt=f"{i:064x}", name="汤") for i in range(16)]
    first = {r["receipt"]: dict(prediction='{"name":"汤","x":1}') for r in refs}
    return refs, first, copy.deepcopy(first)


def test_different_predictions_do_not_block_comparison():
    refs, first, second = sample()
    a, b, c = list(first)[:3]
    second[a]["prediction"] = '{"x":1, "name":"汤"}'
    second[b]["prediction"] = '{"name":"面"}'
    second[c]["prediction"] = "broken"
    report = audit.compare(refs, first, second)
    assert report["agreement"]["text"]["count"] == 13
    assert report["agreement"]["json_object"]["different_receipts"] == [b, c]
    assert report["agreement"]["name_match"]["rate"] == 14 / 16
    assert report["passed_first_repeat"]["json"] == [16, 15]
    assert report["non_comparable_objects"] == [c]
    assert "broken" not in json.dumps(report)


@pytest.mark.parametrize("bad", ["null", "[]", "invalid", '{"a":1,"a":2}', '{"a":NaN}'])
def test_unusable_object_not_scored_as_matching(bad):
    refs, first, second = sample()
    first[refs[0]["receipt"]]["prediction"] = bad
    result = audit.compare(refs, first, first)
    assert result["agreement"]["json_object"]["count"] == 15


@pytest.mark.parametrize("bad", ["order", "missing", "duplicate"])
def test_bad_receipts(bad):
    refs, first, second = sample()
    if bad == "order":
        second = dict(reversed(second.items()))
    if bad == "missing":
        second.popitem()
    if bad == "duplicate":
        refs[0] = refs[1]
    with pytest.raises(ValueError, match="ordered"):
        audit.compare(refs, first, second)
