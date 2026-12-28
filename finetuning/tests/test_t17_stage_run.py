"""Self-authored wiring fixtures; never evidence of actual T17 model quality."""

import json
import sqlite3

import httpx
import pytest

import recipe_distillation.t17_stage_run as stage_run
from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.training_protocol import PROMPT_SHA256
from test_t17_export import synthetic_paths, write


def test_stage_report_persists_simulated_scope_and_full_case_rows(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)

    def toy_merge(model_dir, _adapter_dir, output):
        for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
            (output / name).write_bytes((model_dir / name).read_bytes())
        (output / "model.safetensors").write_bytes(b"self-authored merged weights")

    from recipe_distillation.t17_export import merge

    merge(paths=paths, output_root=tmp_path / "exports", version="fixture", merger=toy_merge)
    export_dir = tmp_path / "exports/fixture"
    manifest = json.loads((export_dir / "manifest.json").read_text())
    config = BaselineConfig(model="Qwen/Qwen3-0.6B", model_revision="pinned-revision",
        seed=17, endpoint="http://127.0.0.1:12345/v1")
    manifest["inference_binding"].update({
        "model_input_policy": "request_only_base", "prompt_sha256": PROMPT_SHA256,
        "tokenizer_sha256": stage_run._sha(stage_run._json({"fixture": True})),
        "decoding_sha256": stage_run._sha(stage_run._json({key: getattr(config, key)
            for key in ("temperature", "seed", "max_tokens", "timeout_seconds")}))})
    write(export_dir / "manifest.json", manifest)
    gold = [{"request_sha256": f"{number:064x}", "source": None,
        "request": {"mode": "retrieve_by_name", "dish_name": f"自编菜{number}"},
        "strata": ["insufficient"], "challenge_tags": [],
        "final": {"kind": "non_success", "expected_status": "insufficient_information",
                  "expected_error_code": "source_not_found", "metrics": {
                      "ingredient_entities": [], "quantity_units": [], "durations": [],
                      "critical_edges": []}}} for number in range(300)]
    monkeypatch.setattr(stage_run, "_gold_snapshot", lambda _: (
        gold, [], {"version": "self-authored"}, "gold-hash"))
    monkeypatch.setattr(stage_run, "load_pinned_tokenizer", lambda *_: (
        object(), {"fixture": True}))
    database = tmp_path / "sources.db"
    sqlite3.connect(database).close()

    class ToyRunner:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def __call__(self, *_):
            return {"content": json.dumps({"contract_version": "1.0",
                "status": "insufficient_information", "error_code": "source_not_found",
                "recipe": None}), "execution": {"fixture": True}}

    result = stage_run.run_stage(stage="merged", database=database, gold_dir=tmp_path / "gold",
        export_dir=export_dir, model_dir=paths["model_dir"], environment=paths["environment"],
        baseline=config, server=None, output_root=tmp_path / "reports", version="toy",
        runner_factory=ToyRunner)
    assert result["case_count"] == 300
    assert result["t17_execution"]["evidence_scope"] == "SIMULATED"
    assert result["files"]["direct.jsonl"]["count"] == 300


def test_stage_run_refuses_gold_gap_before_runner_load(tmp_path, monkeypatch):
    paths = synthetic_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(stage_run, "_gold_snapshot", lambda _: ([], [], {}, "gold-hash"))
    config = BaselineConfig(model="Qwen/Qwen3-0.6B", model_revision="pinned-revision",
        seed=17, endpoint="http://127.0.0.1:12345/v1")
    with pytest.raises((FileNotFoundError, KeyError, ValueError)):
        stage_run.run_stage(stage="adapter", database=tmp_path / "absent.db",
            gold_dir=tmp_path / "gold", export_dir=tmp_path / "absent-export",
            model_dir=paths["model_dir"], environment=paths["environment"],
            baseline=config, server=None, output_root=tmp_path / "reports", version="v1")


def test_gguf_completion_requires_exact_returned_prompt():
    config = BaselineConfig(model="Qwen/Qwen3-0.6B", model_revision="pinned-revision",
        seed=17, endpoint="http://127.0.0.1:12345/v1")

    class Tokenizer:
        def apply_chat_template(self, chat, *, tokenize, **kwargs):
            assert chat == [{"role": "user", "content": "自编输入"}]
            assert kwargs == {"add_generation_prompt": True, "enable_thinking": False}
            return [1, 2, 3] if tokenize else "<|im_start|>user\n自编输入<|im_end|>"

    class Client:
        def __init__(self, returned_prompt):
            self.returned_prompt = returned_prompt

        def post(self, _endpoint, *, json, timeout):
            assert json["prompt"] == "<|im_start|>user\n自编输入<|im_end|>"
            assert timeout == config.timeout_seconds
            return httpx.Response(200, request=httpx.Request("POST", "http://127.0.0.1/"),
                json={"prompt": self.returned_prompt, "content": "{}",
                      "tokens_evaluated": 3, "tokens_predicted": 2, "stop_type": "eos"})

    runner = stage_run._GGUFStageRunner(config, None, None, None, None)
    runner.endpoint = "http://127.0.0.1:12345"
    runner.tokenizer = Tokenizer()
    chat = [{"role": "user", "content": "自编输入"}]
    runner.client = Client("<|im_start|>user\n别的输入<|im_end|>")
    mismatch = runner(chat, "direct", "case")
    assert mismatch["error"] == "inference_failed"
    assert "different prompt" in mismatch["error_detail"]
    assert "content" not in mismatch
    runner.client = Client("<|im_start|>user\n自编输入<|im_end|>")
    matched = runner(chat, "direct", "case")
    assert matched["content"] == "{}" and matched["finish_reason"] == "stop"
    assert matched["execution"]["prompt_sha256"] == matched["execution"][
        "server_prompt_sha256"]
