"""Independent T23 native-input checks; model generation is a Toy tensor append only."""

import hashlib
import json
import multiprocessing
import os
import time
from pathlib import Path

import pytest

from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.model_comparison import MODELS, _json_sha, _verified_execution
from recipe_distillation.native_baseline import PinnedNativeTextRunner, native_input
from recipe_distillation.training_protocol import messages

TOKENIZER_DIR = Path(os.environ.get(
    "COOK_DISTILL_TOKENIZER_DIR", "finetuning/models/qwen3-0.6b"))


def test_native_qwen3_runner_generates_from_the_actual_non_thinking_template_tokens():
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    if not (TOKENIZER_DIR / "tokenizer_config.json").is_file():
        pytest.skip(f"pinned real tokenizer unavailable: {TOKENIZER_DIR}")
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        TOKENIZER_DIR, local_files_only=True, trust_remote_code=False)
    chat = [{"role": "user", "content": "只回答好。"}]
    ids, evidence = native_input(tokenizer, chat, model=MODELS["strict_0_6b"])
    decoded = tokenizer.decode(ids)
    assert "<think>\n\n</think>" in decoded
    assert "只回答好。" in decoded

    observed = []

    class ToyModel:
        def generate(self, tensor, **kwargs):
            observed.append((tensor.tolist()[0], kwargs))
            return torch.cat((tensor, torch.tensor([[tokenizer.eos_token_id]])), dim=1)

    config = BaselineConfig(model=MODELS["strict_0_6b"], model_revision="fixture",
                            seed=1, endpoint="http://127.0.0.1:9999/v1")
    profile = {"repo": config.model, "revision": config.model_revision,
               "compatibility_status": "locally_verified", "max_prompt_tokens": 4096,
               "tokenizer_config_sha256": "a" * 64, "chat_template_sha256": "b" * 64}
    runner = PinnedNativeTextRunner(config, model_dir=TOKENIZER_DIR, profile=profile,
                                    environment={}, tokenizer=tokenizer, model=ToyModel(),
                                    torch_module=torch)
    with runner:
        row = runner(chat, "direct", "synthetic")
    assert observed[0][0] == ids
    assert observed[0][1]["do_sample"] is False
    assert row["execution"] == evidence
    assert row["execution"]["prompt_token_ids_sha256"] == hashlib.sha256(
        json.dumps(ids, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")).encode()).hexdigest()


def test_native_baseline_records_timeout_instead_of_completed_answer_after_deadline():
    torch = pytest.importorskip("torch")

    class TinyTokenizer:
        eos_token_id = 99

        def apply_chat_template(self, *_args, **_kwargs):
            return [1, 2]

        def decode(self, *_args, **_kwargs):
            return "好。"

    class SlowToyModel:
        calls = 0

        def generate(self, tensor, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                time.sleep(0.04)
            return torch.cat((tensor, torch.tensor([[99]])), dim=1)

    config = BaselineConfig(model=MODELS["strict_0_6b"], model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:9999/v1", timeout_seconds=0.01)
    profile = {"repo": config.model, "revision": config.model_revision,
               "compatibility_status": "locally_verified", "max_prompt_tokens": 4096,
               "tokenizer_config_sha256": "a" * 64, "chat_template_sha256": "b" * 64}
    runner = PinnedNativeTextRunner(config, model_dir=TOKENIZER_DIR, profile=profile,
                                    environment={}, tokenizer=TinyTokenizer(),
                                    model=SlowToyModel(), torch_module=torch)
    with runner:
        result = runner([{"role": "user", "content": "自编"}], "direct", "synthetic")
        next_result = runner([{"role": "user", "content": "自编"}], "direct", "synthetic-next")
    assert result["error"] == "timeout" and "content" not in result
    assert next_result["content"] == "好。"
    assert runner.execution_provenance["timeout_policy"] == "toy_posix_timer"


def test_fork_worker_drains_large_reply_reaps_timeout_and_rejects_missing_fork(monkeypatch):
    torch = pytest.importorskip("torch")

    class LargeTokenizer:
        eos_token_id = 99

        def apply_chat_template(self, *_args, **_kwargs):
            return [1, 2]

        def decode(self, *_args, **_kwargs):
            return "自编正文" * 50_000

    class SlowToyModel:
        def generate(self, tensor, **_kwargs):
            time.sleep(0.04)
            return torch.cat((tensor, torch.tensor([[99]])), dim=1)

    config = BaselineConfig(model=MODELS["strict_0_6b"], model_revision="fixture", seed=1,
                            endpoint="http://127.0.0.1:9999/v1", timeout_seconds=0.01)
    profile = {"repo": config.model, "revision": config.model_revision,
               "compatibility_status": "locally_verified", "max_prompt_tokens": 4096,
               "tokenizer_config_sha256": "a" * 64, "chat_template_sha256": "b" * 64}
    runner = PinnedNativeTextRunner(config, model_dir=TOKENIZER_DIR, profile=profile,
                                    environment={}, tokenizer=LargeTokenizer(),
                                    model=SlowToyModel(), torch_module=torch)
    runner._injected = False  # Exercise production fork path with a Toy model only.
    before = {child.pid for child in multiprocessing.active_children()}
    with runner:
        timed_out = runner([{"role": "user", "content": "自编"}], "direct", "synthetic")
        runner.config = config.model_copy(update={"timeout_seconds": 1.0})
        succeeded = runner([{"role": "user", "content": "自编"}], "direct", "synthetic-next")
    assert timed_out["error"] == "timeout" and "content" not in timed_out
    assert len(succeeded["content"]) >= 200_000
    assert {child.pid for child in multiprocessing.active_children()} == before
    monkeypatch.setattr(multiprocessing, "get_all_start_methods", lambda: [])
    with pytest.raises(ValueError, match="requires POSIX fork"):
        runner([{"role": "user", "content": "自编"}], "direct", "synthetic-unsupported")


def test_comparison_rejects_toy_timer_policy_even_with_matching_input_hashes():
    class TinyTokenizer:
        def apply_chat_template(self, *_args, **_kwargs):
            return [1, 2]

    model = "strict_0_6b"
    profile = {"revision": "fixture", "tokenizer_config_sha256": "a" * 64,
               "chat_template_sha256": "b" * 64}
    reference = {"request": {"mode": "retrieve_by_name", "dish_name": "自编菜"}}
    tokenizer = TinyTokenizer()
    rows = {route: [{"source_text": None, "execution": native_input(
        tokenizer, messages(reference["request"], None, route),
        model=MODELS[model])[1]}] for route in ("direct", "layered")}
    runner_path = Path(__file__).resolve().parents[2] / "src/recipe_distillation/native_baseline.py"
    execution = {"status": "VERIFIED_NATIVE_TEXT_EXECUTION",
                 "backend": "transformers_native_text", "timeout_policy": "per_case_fork_kill",
                 "model": MODELS[model], "revision": profile["revision"],
                 "profile_sha256": _json_sha(profile),
                 "runner_sha256": hashlib.sha256(runner_path.read_bytes()).hexdigest(),
                 "template_policy": "qwen3_enable_thinking_false",
                 "text_class": "Qwen3ForCausalLM",
                 "tokenizer_config_sha256": profile["tokenizer_config_sha256"],
                 "chat_template_sha256": profile["chat_template_sha256"]}
    _verified_execution(model, profile, {"execution": execution}, rows, [reference], tokenizer)
    with pytest.raises(ValueError, match="NOT_VERIFIED"):
        _verified_execution(model, profile,
                            {"execution": {**execution, "timeout_policy": "toy_posix_timer"}},
                            rows, [reference], tokenizer)

