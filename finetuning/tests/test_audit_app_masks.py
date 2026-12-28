import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_app_masks as audit  # noqa: E402


class Tokenizer:
    eos_token_id = ord("!")

    def encode(self, text, add_special_tokens=False):
        return list(map(ord, text))

    def __call__(self, text, add_special_tokens=False):
        return {"input_ids": self.encode(text)}

    def apply_chat_template(self, messages, tokenize, add_generation_prompt, enable_thinking):
        text = "abc" if add_generation_prompt else "abcXY!."
        return self.encode(text) if tokenize else text


ROW = dict(
    messages=[
        dict(role=role, content=text)
        for role, text in (("system", "a"), ("user", "b"), ("assistant", "XY"))
    ],
    tokens=7,
    answer_tokens=3,
)


def test_mask_ranges_and_causal_shift(monkeypatch):
    values = audit.check(ROW, Tokenizer(), 10)
    assert values == dict(tokens=7, ignored_prefix=3, answer=2, eos=1, ignored_tail=1)
    assert "预测位置 [2,5)" in audit.intervals(values)
    original = audit.answer_pair
    monkeypatch.setattr(audit, "answer_pair", lambda f: (original(f)[0][:-1], original(f)[1]))
    with pytest.raises(ValueError, match="shift"):
        audit.check(ROW, Tokenizer(), 10)


@pytest.mark.parametrize("index", [0, 3, 5, 6])
def test_mask_corruption(monkeypatch, index):
    original = audit.mask_assistant_answer

    def corrupt(*args):
        feature = original(*args)
        feature["labels"][index] = 0
        return feature

    monkeypatch.setattr(audit, "mask_assistant_answer", corrupt)
    with pytest.raises(ValueError, match="boundary"):
        audit.check(ROW, Tokenizer(), 10)


def test_step_alignment():
    history = [dict(step=i + 1, tokens=8) for i in range(250)]
    audit.check_history(history, [1] * 2000, 8)
    with pytest.raises(ValueError, match="250"):
        audit.check_history(history, [1] * 1999 + [2], 8)
    with pytest.raises(ValueError, match="length"):
        audit.check_history(history[:-1], [1] * 2000, 8)
