import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_app_independent import build  # noqa: E402


def test_cases_are_unique_and_anchored():
    lines = (ROOT / "evaluation/app-independent-v1/cases.txt").read_text().splitlines()
    rows, refs = build(lines, set())
    assert len({r["receipt"] for r in rows}) == 32
    assert sum(len(r["actions"]) for r in refs) == 207
    assert all(len(r["messages"]) == 2 for r in rows)
    with pytest.raises(ValueError, match="Overlapping"):
        build(lines, {"柚香青笋拌梨"})
    with pytest.raises(ValueError, match="Overlapping"):
        build(lines + lines[:1], set())
    with pytest.raises(ValueError, match="Unanchored"):
        build(["切梨|梨切片|煮熟:梨:煮"], set())
