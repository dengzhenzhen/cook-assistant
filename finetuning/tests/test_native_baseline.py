"""Self-authored native input and provenance checks; no Gold inference or model load."""

import copy
import hashlib
import signal
import time
from pathlib import Path

import pytest

from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.model_comparison import MODELS, _json_sha, _verified_execution
from recipe_distillation.native_baseline import PinnedNativeTextRunner, native_input
from recipe_distillation.training_protocol import messages


class TinyTokenizer:
    eos_token_id = 99

    def __init__(self):
        self.kwargs = []

    def apply_chat_template(self, chat, **kwargs):
        self.kwargs.append(kwargs)
        return [1, len(str(chat)), 2]

    def decode(self, tokens, **_kwargs):
        return "好。"


def _config(model):
    return BaselineConfig(model=model, model_revision="fixture-revision", seed=1,
                          endpoint="http://127.0.0.1:9999/v1")


@pytest.mark.parametrize("model,expected", [
    (MODELS["strict_0_6b"], {"enable_thinking": False}),
    (MODELS["comparison_0_8b"], {}),
])
def test_actual_native_input_uses_model_specific_non_thinking_template(model, expected):
    tokenizer = TinyTokenizer()
    chat = [{"role": "user", "content": "自编短句"}]
    tokens, evidence = native_input(tokenizer, chat, model=model)
    assert tokens == [1, len(str(chat)), 2]
    assert {key: value for key, value in tokenizer.kwargs[0].items()
            if key == "enable_thinking"} == expected
    assert evidence["prompt_token_count"] == len(tokens)
    assert len(evidence["model_messages_sha256"]) == 64
    assert len(evidence["prompt_token_ids_sha256"]) == 64


def test_comparison_rejects_http_only_claim_and_changed_actual_messages():
    model = "comparison_0_8b"
    profile = {"repo": MODELS[model], "revision": "fixture-revision",
               "compatibility_status": "locally_verified", "max_prompt_tokens": 4096,
               "tokenizer_config_sha256": "a" * 64, "chat_template_sha256": "b" * 64}
    reference = {"request": {"mode": "retrieve_by_name", "dish_name": "自编菜"}}
    tokenizer = TinyTokenizer()
    row = {"source_text": None, "execution": native_input(tokenizer,
           messages(reference["request"], None, "direct"), model=MODELS[model])[1]}
    layered = {"source_text": None, "execution": native_input(tokenizer,
               messages(reference["request"], None, "layered"), model=MODELS[model])[1]}
    rows = {"direct": [row], "layered": [layered]}
    manifest = {"execution": {"status": "VERIFIED_NATIVE_TEXT_EXECUTION",
               "backend": "transformers_native_text", "timeout_policy": "per_case_fork_kill",
               "model": MODELS[model],
               "runner_sha256": hashlib.sha256((Path(__file__).resolve().parents[1] /
                   "src/recipe_distillation/native_baseline.py").read_bytes()).hexdigest(),
               "revision": profile["revision"], "profile_sha256": _json_sha(profile),
               "template_policy": "qwen3_5_default_text_template",
               "text_class": "Qwen3_5ForCausalLM",
               "tokenizer_config_sha256": profile["tokenizer_config_sha256"],
               "chat_template_sha256": profile["chat_template_sha256"]}}
    _verified_execution(model, profile, manifest, rows, [reference], tokenizer)
    bad = copy.deepcopy(manifest)
    bad["execution"]["backend"] = "openai_compatible_unverified"
    with pytest.raises(ValueError, match="NOT_VERIFIED"):
        _verified_execution(model, profile, bad, rows, [reference], tokenizer)
    changed = copy.deepcopy(rows)
    changed["direct"][0]["execution"]["model_messages_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="actual model input"):
        _verified_execution(model, profile, manifest, changed, [reference], tokenizer)


def test_native_runner_captures_generation_parameters_with_injected_model():
    torch = pytest.importorskip("torch")
    tokenizer = TinyTokenizer()
    observed = []

    class FakeModel:
        def generate(self, tensor, **kwargs):
            observed.append(kwargs)
            return torch.cat((tensor, torch.tensor([[55, 99]])), dim=1)

    model = MODELS["comparison_0_8b"]
    profile = {"repo": model, "revision": "fixture-revision",
               "compatibility_status": "locally_verified", "max_prompt_tokens": 4096,
               "tokenizer_config_sha256": "a" * 64, "chat_template_sha256": "b" * 64}
    runner = PinnedNativeTextRunner(_config(model), model_dir=None, profile=profile,
                                    environment={}, tokenizer=tokenizer, model=FakeModel(),
                                    torch_module=torch)
    with runner:
        result = runner([{"role": "user", "content": "自编"}], "direct", "case")
    assert len(observed) == 1
    assert observed[0]["max_new_tokens"] == 2048
    assert observed[0]["do_sample"] is False
    assert observed[0]["pad_token_id"] == 99
    assert observed[0]["attention_mask"].tolist() == [[1, 1, 1]]
    assert result["finish_reason"] == "stop"
    assert result["execution"]["template_policy"] == "qwen3_5_default_text_template"
    assert result["usage"]["prompt_tokens"] == 3


def test_native_deadline_interrupts_toy_and_kills_stuck_process():
    torch = pytest.importorskip("torch")

    class SlowModel:
        def generate(self, tensor, **_kwargs):
            time.sleep(0.3)
            return torch.cat((tensor, torch.tensor([[99]])), dim=1)

    model = MODELS["strict_0_6b"]
    profile = {"repo": model, "revision": "fixture-revision",
               "compatibility_status": "locally_verified", "max_prompt_tokens": 4096,
               "tokenizer_config_sha256": "a" * 64, "chat_template_sha256": "b" * 64}
    config = _config(model).model_copy(update={"timeout_seconds": 0.02})
    runner = PinnedNativeTextRunner(config, model_dir=None, profile=profile,
                                    environment={}, tokenizer=TinyTokenizer(), model=SlowModel(),
                                    torch_module=torch)
    previous = signal.getsignal(signal.SIGALRM)
    started = time.monotonic()
    with runner:
        interrupted = runner([{"role": "user", "content": "自编"}], "direct", "case")
        assert interrupted["error"] == "timeout" and "content" not in interrupted
        assert time.monotonic() - started < 0.3
        assert signal.getsignal(signal.SIGALRM) == previous

        # Exercise the production fork/kill branch with a Toy model; no real model is loaded.
        runner._injected = False
        started = time.monotonic()
        bounded = runner([{"role": "user", "content": "自编"}], "direct", "case")
    assert bounded["error"] == "timeout" and "content" not in bounded
    assert time.monotonic() - started < 0.3


def test_native_worker_drains_large_reply_before_waiting_for_exit():
    torch = pytest.importorskip("torch")

    class LargeTokenizer(TinyTokenizer):
        def decode(self, _tokens, **_kwargs):
            return "自编正文" * 100_000

    class FastModel:
        def generate(self, tensor, **_kwargs):
            return torch.cat((tensor, torch.tensor([[99]])), dim=1)

    model = MODELS["strict_0_6b"]
    profile = {"repo": model, "revision": "fixture-revision",
               "compatibility_status": "locally_verified", "max_prompt_tokens": 4096,
               "tokenizer_config_sha256": "a" * 64, "chat_template_sha256": "b" * 64}
    config = _config(model).model_copy(update={"timeout_seconds": 2.0})
    runner = PinnedNativeTextRunner(config, model_dir=None, profile=profile,
                                    environment={}, tokenizer=LargeTokenizer(), model=FastModel(),
                                    torch_module=torch)
    with runner:
        runner._injected = False
        result = runner([{"role": "user", "content": "自编"}], "direct", "case")
    assert result["finish_reason"] == "stop"
    assert len(result["content"]) > 200_000
