"""Independent T23 matrix producer checks with self-authored validation rows only."""

import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from recipe_distillation import ablation_execution, t23_training
from recipe_distillation.ablation_execution import VerifiedAdapterRunner
from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.native_baseline import PinnedNativeTextRunner, native_input
from recipe_distillation.rag_index import IndexConfig
from recipe_distillation.rag_routing import (
    RoutingConfig,
    _context_messages,
    _token_count,
    route_request,
)
from recipe_distillation.t23_training import load_qwen35_text_tokenizer


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ByteTokenizer:
    def apply_chat_template(self, messages, **kwargs):
        assert kwargs.get("add_generation_prompt") is True
        return [ord(char) % 256 for char in json.dumps(messages, ensure_ascii=False)]


class ToyNativeRunner(PinnedNativeTextRunner):
    def __init__(self, config, route):
        self.config = config
        self.route = route
        self.model = object()
        self.execution_provenance = {
            "status": "VERIFIED_NATIVE_TEXT_EXECUTION", "backend": "transformers_native_text",
            "runner_sha256": _sha(Path(ablation_execution.__file__).with_name(
                "native_baseline.py")), "model": config.model,
            "revision": config.model_revision, "profile_sha256": "fixture-profile"}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.model = None

    def __call__(self, _chat, _route, _case_id):
        return {"content": json.dumps({"contract_version": "1.0",
                "status": "insufficient_information", "error_code": "source_not_found",
                "recipe": None}), "usage": {"prompt_tokens": 10,
                "completion_tokens": 4}, "latency_ms": 2,
                "response_model": self.config.model}


def _config(model):
    return BaselineConfig(model=model, model_revision="fixture-revision", seed=3,
                          endpoint="http://127.0.0.1:1/v1")


def test_qwen35_validation_writes_both_routes_and_rag_rows_with_text_loader(tmp_path,
                                                                             monkeypatch):
    gold = {"request_sha256": "a" * 64, "source": None,
            "request": {"mode": "retrieve_by_name", "dish_name": "自编无来源菜"},
            "strata": ["insufficient"], "challenge_tags": ["unseen_name"],
            "final": {"kind": "non_success", "expected_status": "insufficient_information",
                      "expected_error_code": "source_not_found", "metrics": {
                          "ingredient_entities": [], "quantity_units": [], "durations": [],
                          "critical_edges": []}}}
    evidence = {"version": "t16-validation-input-1", "dataset_sha256": "fixture-validation",
                "direct": {"gold_exclusion_manifest_sha256": "fixture-exclusion"},
                "case_count": 1}
    monkeypatch.setattr(ablation_execution, "validation_pair",
                        lambda *_: ([gold], [None], evidence))
    monkeypatch.setattr(ablation_execution, "load_index", lambda *_: (
        [], IndexConfig(), {"experiment_eligible": True, "purpose": "experiment",
                            "gold_manifest_sha256": "fixture-exclusion", "query_count": 100,
                            "catalog_sha256": "fixture-catalog",
                            "documents_sha256": "fixture-index"}))
    monkeypatch.setattr(ablation_execution, "alias_map", lambda *_: ({}, "fixture-catalog"))
    loaded = []

    def text_loader(model_dir, profile_path):
        loaded.append((model_dir, profile_path))
        return ByteTokenizer(), {"model": "fixture-qwen35-tokenizer"}

    monkeypatch.setattr(t23_training, "load_qwen35_text_tokenizer", text_loader)
    model_dir, profile = tmp_path / "model", tmp_path / "profile.json"
    result = ablation_execution.run_paired_ablation(
        stage="validation", database=None, pack_dirs={}, review_files={}, gold_dir=None,
        index_dir=tmp_path / "index", catalog=tmp_path / "catalog",
        tokenizer_dir=model_dir, environment=profile,
        baseline=_config("Qwen/Qwen3.5-0.8B"), routing=RoutingConfig(),
        runner_factory=ToyNativeRunner, variant="base", output_root=tmp_path / "runs",
        version="fixture", expected_model="Qwen/Qwen3.5-0.8B")
    assert loaded == [(model_dir, profile)]
    base, rag = Path(result["base_dir"]), Path(result["rag_dir"])
    for route in ("direct", "layered"):
        assert len((base / f"{route}.jsonl").read_text().splitlines()) == 1
        assert len((rag / f"rag_{route}.jsonl").read_text().splitlines()) == 1
    assert json.loads((base / "manifest.json").read_text())["ablation_binding"][
        "base_model_revision"] == "fixture-revision"
    assert json.loads((rag / "rag_direct.jsonl").read_text())["routing"]["state"] == (
        "source_not_found")


def test_qwen35_final_rejects_missing_freeze_before_gold_or_model(tmp_path, monkeypatch):
    monkeypatch.setattr(ablation_execution, "_gold_snapshot",
                        lambda *_: pytest.fail("Gold opened before validation freeze"))
    with pytest.raises(ValueError, match="prior frozen validation"):
        ablation_execution.run_paired_ablation(
            stage="final", database=tmp_path / "db", pack_dirs=None, review_files=None,
            gold_dir=tmp_path / "gold", index_dir=tmp_path / "index",
            catalog=tmp_path / "catalog", tokenizer_dir=tmp_path / "tokenizer",
            environment=tmp_path / "profile", baseline=_config("Qwen/Qwen3.5-0.8B"),
            routing=RoutingConfig(), runner_factory=lambda *_: pytest.fail("model loaded"),
            variant="base", output_root=tmp_path / "runs", version="no-freeze",
            expected_model="Qwen/Qwen3.5-0.8B")
    assert not (tmp_path / "runs").exists()


def test_qwen35_adapter_guard_binds_t23_full_pilot_route_and_peft_load(tmp_path, monkeypatch):
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    weights = adapter / "adapter_model.safetensors"
    weights.write_bytes(b"self-authored-adapter-format-fixture")
    configuration = adapter / "adapter_config.json"
    configuration.write_text(json.dumps({"peft_type": "LORA", "task_type": "CAUSAL_LM",
        "base_model_name_or_path": "Qwen/Qwen3.5-0.8B"}))
    pilot = tmp_path / "pilot-run-manifest.json"
    pilot.write_text(json.dumps({"pilot_version": "t23-qwen35-pilot-1.0",
        "real_model_training": True, "execution_scope": "FULL_PILOT", "route": "direct",
        "preflight": {"model": {"revision": "fixture-revision"}},
        "trainer": {"adapter_model_sha256": _sha(weights),
                    "adapter_config_sha256": _sha(configuration)}}))
    config = _config("Qwen/Qwen3.5-0.8B")
    profile = {"repo": config.model, "revision": config.model_revision,
               "compatibility_status": "locally_verified",
               "tokenizer_config_sha256": "fixture-tokenizer", "chat_template_sha256": "fixture-chat"}
    with pytest.raises(ValueError, match="full T15 pilot"):
        VerifiedAdapterRunner(config, model_dir=tmp_path, profile=profile,
            environment={}, adapter_dir=adapter, pilot_manifest=pilot,
            expected_route="layered").__enter__()

    calls = []

    def fake_base_enter(self):
        self.model = object()
        return self

    class FakePeft:
        @staticmethod
        def from_pretrained(model, directory, *, is_trainable):
            calls.append((model, directory, is_trainable))
            return SimpleNamespace(eval=lambda: None)

    monkeypatch.setattr(PinnedNativeTextRunner, "__enter__", fake_base_enter)
    monkeypatch.setitem(sys.modules, "peft", SimpleNamespace(PeftModel=FakePeft))
    runner = VerifiedAdapterRunner(config, model_dir=tmp_path, profile=profile,
        environment={}, adapter_dir=adapter, pilot_manifest=pilot,
        expected_route="direct")
    assert runner.__enter__().execution_provenance["adapter_route"] == "direct"
    assert len(calls) == 1 and calls[0][1:] == (adapter, False)


def test_qwen35_actual_tokenizer_refuses_rag_prompt_over_hard_cap():
    transformers = pytest.importorskip("transformers")
    if transformers.__version__ != "5.3.0":
        pytest.skip("requires the locked Qwen3.5 Transformers 5.3 tokenizer")
    configured = os.environ.get("COOK_DISTILL_T23_MODEL_DIR")
    if not configured:
        pytest.skip("set COOK_DISTILL_T23_MODEL_DIR to the pinned Qwen3.5 files")
    tokenizer, _ = load_qwen35_text_tokenizer(
        Path(configured), Path(__file__).resolve().parents[2] /
        "configs/t23-qwen3.5-0.8b-profile.json")
    request = {"mode": "extract_text", "text": "鸡蛋" * 300}
    messages = _context_messages(request, request["text"], "direct", [])
    actual, _ = native_input(tokenizer, messages, model="Qwen/Qwen3.5-0.8B")
    assert len(actual) > 256
    routed = route_request(request, "direct", [], {}, IndexConfig(),
                           RoutingConfig(max_prompt_tokens=256), tokenizer,
                           model="Qwen/Qwen3.5-0.8B")
    assert routed["state"] == "prompt_over_budget"
    assert routed["terminal_result"]["status"] == "needs_human_review"


def test_old_qwen3_list_tokenizer_keeps_non_thinking_count():
    class ListTokenizer:
        def apply_chat_template(self, _chat, **kwargs):
            assert kwargs == {"tokenize": True, "add_generation_prompt": True,
                              "enable_thinking": False}
            return [3, 4, 5, 6]

    assert _token_count(ListTokenizer(), [{"role": "user", "content": "菜"}]) == 4
