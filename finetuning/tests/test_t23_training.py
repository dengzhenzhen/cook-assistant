"""Self-authored T23 text-template and loader guards; no model training or Gold."""

import json
import os
import shutil
from pathlib import Path

import pytest

from recipe_distillation.pilot_training import PilotConfig
from recipe_distillation.t23_pilot import preflight_qwen35
from recipe_distillation.t23_training import (
    mask_qwen35_answer,
    verify_qwen35_text_files,
    verify_text_weight_index,
)


class TextTemplateToy:
    eos_token_id = 9

    def __init__(self):
        self.calls = []

    def apply_chat_template(self, chat, **kwargs):
        self.calls.append(kwargs)
        assert "enable_thinking" not in kwargs
        if kwargs["add_generation_prompt"]:
            return {"input_ids": [1, 2]}
        return {"input_ids": [1, 2, 3, 9, 4]}

    def __call__(self, text, **kwargs):
        assert text == "好" and kwargs == {"add_special_tokens": False}
        return {"input_ids": [3]}


def test_qwen35_template_mask_trains_only_answer_and_eos():
    tokenizer = TextTemplateToy()
    chat = [{"role": "system", "content": "规则"},
            {"role": "user", "content": "问题"},
            {"role": "assistant", "content": "好"}]
    result = mask_qwen35_answer(tokenizer, chat, 4096)
    assert result["input_ids"] == [1, 2, 3, 9, 4]
    assert result["labels"] == [-100, -100, 3, 9, -100]
    assert result["answer_tokens_with_eos"] == 2
    assert all("enable_thinking" not in call for call in tokenizer.calls)
    with pytest.raises(ValueError, match="length mismatch"):
        mask_qwen35_answer(tokenizer, chat, 4)


def test_profile_mismatch_rejects_before_any_model_file_read(tmp_path):
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({"repo": "Qwen/Qwen3.5-0.8B",
                                   "revision": "wrong"}), encoding="utf-8")
    with pytest.raises(ValueError, match="pinned revision"):
        verify_qwen35_text_files(tmp_path / "missing-model", profile)


def _pilot_config():
    config = Path(__file__).resolve().parents[1] / "configs/t15-pilot-v1.json"
    return PilotConfig.model_validate_json(config.read_text(encoding="utf-8"))


def _preflight_args(tmp_path, config):
    return dict(pack_dirs={"direct": tmp_path / "direct", "layered": tmp_path / "layered"},
                gold_dir=tmp_path / "absent-gold", baseline_dir=tmp_path / "baseline06",
                model_dir=tmp_path / "model08", profile_path=tmp_path / "profile08",
                t15_budget=tmp_path / "budget15", config=config,
                strict_tokenizer_dir=tmp_path / "model06",
                strict_environment=tmp_path / "environment06",
                strict_config=config, strict_profile_path=tmp_path / "profile06",
                comparison_baseline_dir=tmp_path / "baseline08",
                strict_reviews=tmp_path / "review06",
                comparison_reviews=tmp_path / "review08",
                comparison_smoke=tmp_path / "smoke08",
                comparison_budget=tmp_path / "budget23")


def test_t23_training_rejects_missing_gold_before_model_or_optimizer(tmp_path, monkeypatch):
    config = _pilot_config()
    monkeypatch.setattr("recipe_distillation.t23_pilot.verify_qwen35_text_files",
                        lambda *_: pytest.fail("model files checked before T15 Gold gate"))
    with pytest.raises((FileNotFoundError, ValueError)):
        preflight_qwen35(**_preflight_args(tmp_path, config))


def test_t23_first_pilot_requires_identical_training_config_before_gold(tmp_path):
    config = _pilot_config()
    other = config.model_copy(update={"seed": config.seed + 1})
    with pytest.raises(ValueError, match="identical config"):
        preflight_qwen35(**{**_preflight_args(tmp_path, config), "strict_config": other})


def test_actual_pinned_qwen35_template_boundary_when_available():
    directory = os.environ.get("COOK_T23_TOKENIZER_DIR")
    if directory is None:
        pytest.skip("set COOK_T23_TOKENIZER_DIR to the pinned tokenizer for engineering check")
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True,
                                               trust_remote_code=False)
    chat = [{"role": "system", "content": "只输出 JSON"},
            {"role": "user", "content": "鸡蛋2个"},
            {"role": "assistant", "content": '{"status":"success"}'}]
    result = mask_qwen35_answer(tokenizer, chat, 4096)
    assert result["labels"][:result["prefix_tokens"]] == [-100] * result["prefix_tokens"]
    assert [token for token in result["labels"] if token != -100][-1] == tokenizer.eos_token_id


def test_actual_pinned_qwen35_checkpoint_inventory_when_available():
    directory = os.environ.get("COOK_T23_TOKENIZER_DIR")
    if directory is None:
        pytest.skip("set COOK_T23_TOKENIZER_DIR to the pinned checkpoint")
    assert verify_text_weight_index(Path(directory)) == {
        "text": 320, "visual": 153, "mtp": 15,
    }


def test_frozen_budget_reserves_one_full_pilot_and_binds_resume(tmp_path):
    from recipe_distillation.t23_pilot import _reserve_full_pilot, _sha_json

    budget = tmp_path / "budget.json"
    approval = {"version": "t23-stage2-budget-2",
                "approval_path": str(budget.resolve())}
    budget.write_text(json.dumps(approval), encoding="utf-8")
    report = {"comparison_budget_identity": _sha_json(approval), "route": "direct"}
    target = tmp_path / "runs" / "first"
    other = tmp_path / "other" / "second"
    checkpoint = target / "checkpoint-1"
    with _reserve_full_pilot(budget, report, target, None):
        with pytest.raises(ValueError, match="already running"):
            with _reserve_full_pilot(budget, report, other, None):
                pytest.fail("concurrent trial was admitted")
    with pytest.raises(ValueError, match="already reserved"):
        with _reserve_full_pilot(budget, report, other, None):
            pytest.fail("repeat trial was admitted")
    with pytest.raises(ValueError, match="does not match"):
        with _reserve_full_pilot(budget, report, other, checkpoint):
            pytest.fail("resume under a different target was admitted")
    with _reserve_full_pilot(budget, report, target, checkpoint):
        pass

    copied = tmp_path / "copied" / budget.name
    copied.parent.mkdir()
    shutil.copyfile(budget, copied)
    with pytest.raises(ValueError, match="outside its approved path"):
        with _reserve_full_pilot(copied, report, other, None):
            pytest.fail("copied approval was admitted")
