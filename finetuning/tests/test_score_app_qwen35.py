import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import score_app_qwen35 as audit  # noqa: E402


def test_pair():
    a = dict(
        json=True,
        parse_result=False,
        name_match=True,
        default_kitchen=False,
        reasons=["bad", "other"],
    )
    b = dict(json=True, parse_result=True, name_match=False, default_kitchen=False, reasons=["bad"])
    assert audit.compare(a, b) == (
        dict(
            json="both_pass",
            parse_result="qwen35_base",
            name_match="qwen3_base",
            default_kitchen="both_fail",
        ),
        ["bad"],
    )


@pytest.mark.parametrize(
    "change", [{"output_tokens": 0}, {"input_tokens": True}, {"stop": "length"}, {"stop": "error"}]
)
def test_invalid_stop(change):
    item = dict(
        binding_sha256=audit.digest({}),
        prediction="{}",
        input_tokens=400,
        output_tokens=5,
        stop="eos",
    )
    audit.check_prediction(dict(item, checksum=audit.digest(item)), {})
    item.update(change)
    with pytest.raises(ValueError, match="length"):
        audit.check_prediction(dict(item, checksum=audit.digest(item)), {})


def test_checksum():
    row = dict(
        binding_sha256=audit.digest({}),
        prediction="{}",
        input_tokens=400,
        output_tokens=5,
        stop="eos",
    )
    row["checksum"] = audit.digest(row)
    with pytest.raises(ValueError, match="checksum"):
        audit.check_prediction(row, {"model": "changed"})
    with pytest.raises(ValueError, match="checksum"):
        audit.check_prediction(dict(row, prediction="other"), {})


@pytest.mark.parametrize("tamper", ["digest", "input_tokens"])
def test_resigned_invalid_prefix(tamper):
    prompts = [[1, 2, 3]]
    binding = dict(prompts_sha256=audit.digest([[1, 3, 2]] if tamper == "digest" else prompts))
    row = dict(
        binding_sha256=audit.digest(binding),
        prediction="{}",
        input_tokens=4 if tamper == "input_tokens" else 3,
        output_tokens=5,
        stop="eos",
    )
    row["checksum"] = audit.digest(row)
    audit.check_prediction(row, binding)
    with pytest.raises(ValueError, match="prompt digest|input token"):
        audit.verify_prefixes(prompts, binding, [row])
