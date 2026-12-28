"""Read-only T23 Qwen3.5 artifact and local API scope checks; no quality benchmark."""

import hashlib
import json
import os
from pathlib import Path

import httpx
from transformers import AutoTokenizer

from recipe_distillation.evaluation import BaselineConfig, OpenAICompatibleRunner

ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = Path(os.environ.get("COOK_DISTILL_QWEN35_DIR", "/tmp/recipe-distillation-t23-model"))
REPLAY = Path(os.environ.get("COOK_DISTILL_T23_SMOKE_REPLAY", "/tmp/t23-qa-smoke-replay.json"))
ARTIFACTS = {"config.json": "config_sha256", "LICENSE": "license_sha256",
             "tokenizer_config.json": "tokenizer_config_sha256",
             "chat_template.jinja": "chat_template_sha256",
             "model.safetensors-00001-of-00001.safetensors": "model_safetensors_sha256"}


def _file_sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_read_only_pinned_artifacts_and_independent_smoke_replay_match():
    profile_path = ROOT / "configs/t23-qwen3.5-0.8b-profile.json"
    profile = json.loads(profile_path.read_text())
    committed = json.loads((ROOT / "reports/t23-engineering-smoke.json").read_text())
    assert REPLAY.is_file(), f"independent replay missing: {REPLAY}"
    replay = json.loads(REPLAY.read_text())
    for name, key in ARTIFACTS.items():
        assert _file_sha(MODEL_DIR / name) == profile[key]
    assert _file_sha(profile_path) == committed["profile_sha256"] == replay["profile_sha256"]
    for key in ("model", "revision", "text_class", "parameter_count", "missing_weight_keys",
                "unexpected_weight_keys", "vision_component_loaded", "generated_token_ids",
                "generated_text", "prompt_contains_empty_think_block", "transformers"):
        assert replay[key] == committed[key]
    assert replay["text_class"] == "Qwen3_5ForCausalLM"
    assert replay["parameter_count"] == 752393024
    assert replay["generated_text"] == "好。"
    assert replay["prompt_contains_empty_think_block"] is True
    assert replay["missing_weight_keys"] == replay["unexpected_weight_keys"] == 0
    assert replay["vision_component_loaded"] is False
    assert replay["no_training_or_paid_api"] is True


def test_local_qwen35_tokenizer_default_has_empty_think_block_only():
    tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR, local_files_only=True,
                                               trust_remote_code=False)
    prompt = tokenizer.apply_chat_template([{"role": "user", "content": "只回答好。"}],
                                            tokenize=False, add_generation_prompt=True)
    assert "<think>\n\n</think>" in prompt
    assert tokenizer.chat_template is not None


def test_t12_openai_payload_does_not_prove_server_side_template_policy():
    observed = []

    def handler(request):
        observed.append(json.loads(request.content))
        return httpx.Response(200, json={"model": "Qwen/Qwen3.5-0.8B", "choices": [{
            "message": {"content": "{}"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    config = BaselineConfig.model_validate_json(
        (ROOT / "configs/t23-qwen3.5-0.8b-baseline.json").read_text())
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        response = OpenAICompatibleRunner(config, client)(
            [{"role": "user", "content": "只回答好。"}], "direct", "synthetic-case")
    assert response["response_model"] == "Qwen/Qwen3.5-0.8B"
    assert len(observed) == 1
    assert set(observed[0]) == {"model", "messages", "temperature", "max_tokens", "seed", "stream"}
    # The local server's own template and text-only settings are outside this T12 request.
