import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import compare_app_lengths as compare  # noqa: E402


def feature(prefix, answer):
    labels = [1] * (answer - 1) + [9]
    return dict(
        input_ids=[2] * prefix + labels + [0],
        labels=[-100] * prefix + labels + [-100],
        prefix_tokens=prefix,
        answer_tokens_with_eos=answer,
        masked_template_tail_tokens=1,
    )


@pytest.mark.parametrize(
    ("prefix", "answer", "context", "generation"),
    [(2047, 2048, False, False), (2048, 2048, True, False), (2, 2049, False, True)],
)
def test_limits(prefix, answer, context, generation):
    stats = compare.measure(feature(prefix, answer), 9)
    assert stats["over_context"] is context and stats["over_generation_limit"] is generation
    assert stats["output_tokens"] == answer - 1 and stats["full_tokens"] == prefix + answer + 1


@pytest.mark.parametrize("index", [0, 2, 3, 4])
def test_mask(index):
    sample = feature(2, 2)
    sample["labels"][index] = 3
    with pytest.raises(ValueError):
        compare.measure(sample, 9)


def test_pair():
    strict = dict(
        manifest="m",
        tokenizer={},
        records=[
            dict(receipt=split, split=split, stats=compare.measure(feature(2, 2), 9))
            for split in ("train", "validation")
        ],
    )
    second = copy.deepcopy(strict)
    second["records"][0]["stats"] = compare.measure(feature(3, 2), 9)
    assert compare.pair(strict, second)["summary"]["qwen35"]["train"]["max_full"] == 6
    second["records"].reverse()
    with pytest.raises(ValueError):
        compare.pair(strict, second)
    with pytest.raises(ValueError):
        compare.pair(strict, dict(strict, manifest="different"))
