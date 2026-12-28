import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from summarize_app_cpu import sensitivity  # noqa: E402


def test_paired_recipe_sampling_preserves_action_denominator_and_order():
    a = [dict(receipt="1", total=2, missing=[1]), dict(receipt="2", total=8, missing=[])]
    b = [dict(a[0], missing=[]), dict(a[1], missing=[1, 2])]
    result = sensitivity(a, b, [0, 1], 1000)
    assert result == dict(count=2, delta_pp=-10, paired_bootstrap_pp=[-25, 50])
    assert sensitivity(a, b, [1], 1000)["delta_pp"] == -25
    with pytest.raises(ValueError):
        sensitivity(a, b[::-1], [0, 1])
