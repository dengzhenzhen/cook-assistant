"""Self-authored format tests; never count as human validation or a model run."""

import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import recipe_distillation.ablation_execution as execution_module
import recipe_distillation.rag_routing as routing_module
from recipe_distillation.ablation import VERSION, compare, freeze_validation
from recipe_distillation.ablation_execution import (
    VerifiedAdapterRunner,
    _final_static_preflight,
    run_paired_ablation,
    validation_pair,
    validation_snapshot,
    verified_route_execution,
    verify_recorded_manifest,
)
from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.native_baseline import PinnedNativeTextRunner
from recipe_distillation.rag_routing import RoutingConfig
from recipe_distillation.training_protocol import (
    PROMPT_SHA256,
    SCHEMA_SHA256,
    expected_answer,
    messages,
)
from test_ablation import _fixture as matrix_fixture
from test_gold_review import fixture as review_fixture


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _pack(tmp_path):
    _, _, _, review_file, record = review_fixture(tmp_path)
    source_text = record["request"]["text"]
    sample = {"request_sha256": record["request_sha256"],
              "source_key": [record["source"]["source_id"],
                             record["source"]["source_version"]],
              "source_text": source_text, "raw_hash": _sha(source_text.encode()),
              "split": "validation", "augmented": False,
              "prompt_sha256": PROMPT_SHA256,
              "response_schema_sha256": SCHEMA_SHA256,
              "request": record["request"], "route": "direct",
              "messages": [*messages(record["request"], source_text, "direct"),
                           {"role": "assistant", "content": json.dumps(
                               expected_answer(record["final"]), ensure_ascii=False,
                               sort_keys=True, separators=(",", ":"))}]}
    directory = tmp_path / "pack"
    directory.mkdir()
    data = (json.dumps(sample, ensure_ascii=False) + "\n").encode()
    (directory / "validation.jsonl").write_bytes(data)
    manifest = {"training_eligible": True,
                "review_records_sha256": _sha(review_file.read_bytes()),
                "gold_manifest_sha256": "excluded-gold",
                "split_counts": {"validation": 1},
                "files": {"validation.jsonl": {"count": 1, "sha256": _sha(data)}}}
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return directory, review_file, record


def test_t11_validation_rejects_simulated_review_and_rewritten_source(tmp_path):
    directory, review_file, record = _pack(tmp_path)
    with pytest.raises(ValueError, match="simulated"):
        validation_snapshot(directory, review_file)
    record["request_provenance"]["kind"] = "licensed_source"
    review_file.write_text(json.dumps(record, ensure_ascii=False) + "\n")
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["review_records_sha256"] = _sha(review_file.read_bytes())
    manifest_path.write_text(json.dumps(manifest))
    gold, sources, evidence = validation_snapshot(directory, review_file)
    assert len(gold) == 1 and sources == [record["request"]["text"]]
    assert evidence["case_count"] == 1 and evidence["dataset_sha256"]
    sample_path = directory / "validation.jsonl"
    sample = json.loads(sample_path.read_text())
    sample["source_text"] = "tampered source"
    data = (json.dumps(sample) + "\n").encode()
    sample_path.write_bytes(data)
    manifest["files"]["validation.jsonl"]["sha256"] = _sha(data)
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="does not match audited review"):
        validation_snapshot(directory, review_file)


def test_validation_pair_requires_same_canonical_recipe_not_only_metric_labels(
        tmp_path, monkeypatch):
    pair = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())
    metrics = {name: [] for name in ("ingredient_entities", "quantity_units", "durations",
                                      "critical_edges", "continuous_groups")}
    def reviewed(route):
        return {"request_sha256": "a" * 64, "source": None,
                "request": {"mode": "extract_text", "text": pair["source_text"]},
                "strata": ["normal"], "challenge_tags": [],
                "final": {"kind": "recipe", "route": route, "expected_status": "success",
                          "expected_error_code": None, "metrics": metrics,
                          "output": pair[route]}}

    def snapshot(_pack, _reviews, *, expected_route):
        return [reviewed(expected_route)], [pair["source_text"]], {
            "gold_exclusion_manifest_sha256": "gold-exclusion"}

    monkeypatch.setattr(execution_module, "validation_snapshot", snapshot)
    packs = {route: tmp_path / route for route in ("direct", "layered")}
    assert validation_pair(packs, packs)[2]["case_count"] == 1
    original = execution_module.convert_layered

    def different_truth(source, output):
        recipe = original(source, output)
        return recipe.model_copy(update={"servings": recipe.servings + 1})

    monkeypatch.setattr(execution_module, "convert_layered", different_truth)
    with pytest.raises(ValueError, match="reviewed recipe truths differ"):
        validation_pair(packs, packs)


def test_binding_refuses_manifest_only_adapter_claim(tmp_path):
    manifest = {"execution": {"status": "VERIFIED_NATIVE_TEXT_EXECUTION",
                              "backend": "transformers_native_text",
                              "adapter_sha256": "claimed"},
                "config": {"model": "Qwen/Qwen3-0.6B", "model_revision": "revision"}}
    with pytest.raises(ValueError, match="live loaded native runner"):
        verified_route_execution(None)
    with pytest.raises(ValueError, match="actual execution provenance"):
        verify_recorded_manifest(manifest)


def test_route_specific_toy_pair_writes_real_t12_t14_rows_without_model(tmp_path, monkeypatch):
    gold = {"request_sha256": "a" * 64, "source": None,
            "request": {"mode": "retrieve_by_name", "dish_name": "自编无来源菜"},
            "strata": ["insufficient"], "challenge_tags": ["unseen_name"],
            "final": {"kind": "non_success", "expected_status": "insufficient_information",
                      "expected_error_code": "source_not_found", "metrics": {
                          "ingredient_entities": [], "quantity_units": [], "durations": [],
                          "critical_edges": []}}}
    evidence = {"version": "t16-validation-input-1", "dataset_sha256": "toy-validation",
                "direct": {"gold_exclusion_manifest_sha256": "excluded-gold"},
                "case_count": 1}
    monkeypatch.setattr(execution_module, "validation_pair",
                        lambda *_: ([gold], [None], evidence))
    monkeypatch.setattr(execution_module, "load_index", lambda *_: (
        [], type("Index", (), {"near_duplicate_threshold": 0.8})(),
        {"experiment_eligible": True, "purpose": "experiment",
         "gold_manifest_sha256": "excluded-gold", "query_count": 100,
         "catalog_sha256": "catalog", "documents_sha256": "empty-index"}))
    monkeypatch.setattr(execution_module, "alias_map", lambda *_: ({}, "catalog"))
    monkeypatch.setattr(execution_module, "load_pinned_tokenizer",
                        lambda *_: (object(), {"toy_tokenizer": True}))

    def unavailable(_request, _route, *_args):
        return {"state": "source_not_found", "terminal_result": {
            "contract_version": "1.0", "status": "insufficient_information",
            "error_code": "source_not_found", "recipe": None,
            "message": "No reviewed source exists"},
            "messages": None, "source_text": None, "used_sources": [],
            "base_prompt_tokens": 10, "prompt_tokens": 10,
            "prompt_token_delta": 0, "retrieval_latency_ms": 1}

    monkeypatch.setattr(routing_module, "route_request", unavailable)
    backend_hash = _sha(Path(execution_module.__file__).with_name(
        "native_baseline.py").read_bytes())
    refusal = json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                          "error_code": "source_not_found", "recipe": None})

    class ToyRunner(PinnedNativeTextRunner):
        def __init__(self, config, route, fine):
            self.model = object()
            self.config = config
            self.route = route
            self.fine = fine
            self.execution_provenance = {
                "status": "VERIFIED_NATIVE_TEXT_EXECUTION", "backend": "transformers_native_text",
                "runner_sha256": backend_hash, "model": config.model,
                "revision": config.model_revision, "profile_sha256": "toy-profile"}
            if fine:
                self.execution_provenance.update({"adapter_sha256": "adapter-" + route,
                    "adapter_route": route, "pilot_manifest_sha256": "pilot-" + route})

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.model = None

        def __call__(self, chat, _route, _case_id):
            return {"content": refusal, "usage": {"prompt_tokens": 10,
                    "completion_tokens": 4}, "latency_ms": 2,
                    "response_model": self.config.model,
                    "execution": {"model_messages_sha256": _sha(json.dumps(chat,
                        ensure_ascii=False, sort_keys=True,
                        separators=(",", ":")).encode()),
                        "prompt_token_ids_sha256": "b" * 64, "prompt_token_count": 10}}

    config = BaselineConfig(model="Qwen/Qwen3-0.6B", model_revision="rev", seed=1,
                            endpoint="http://127.0.0.1:8000/v1")
    spec = {"version": VERSION, "stage": "validation", "runs": {}}
    for variant in ("base", "finetuned"):
        result = run_paired_ablation(stage="validation", database=None, pack_dirs={},
            review_files={}, gold_dir=None, index_dir=tmp_path / "index",
            catalog=tmp_path / "catalog", tokenizer_dir=tmp_path / "tokenizer",
            environment=tmp_path / "environment", baseline=config, routing=RoutingConfig(),
            runner_factory=lambda cfg, route, fine=variant == "finetuned": ToyRunner(
                cfg, route, fine), variant=variant, output_root=tmp_path / "runs",
            version=variant)
        spec["runs"][variant] = {"directory": result["base_dir"]}
        spec["runs"][variant + "_rag"] = {"directory": result["rag_dir"]}
    report = compare(spec)
    assert report["case_count"] == 1 and report["status"] == "BLOCKED"
    assert report["runs"]["finetuned"]["binding"]["adapter_sha256"] == {
        "direct": "adapter-direct", "layered": "adapter-layered"}
    assert report["paired"][0]["groups"]["base"]["output_tokens"] == 4
    assert report["paired"][0]["groups"]["base_rag"]["accepted"] is False
    assert report["paired"][0]["groups"]["base_rag"]["total_latency_ms"] == 1


def test_final_refuses_gold_inference_before_validation_freeze(tmp_path):
    with pytest.raises(ValueError, match="prior frozen validation"):
        run_paired_ablation(stage="final", database=tmp_path / "db", pack_dirs=None,
            review_files=None, gold_dir=tmp_path / "gold", index_dir=tmp_path / "index",
            catalog=tmp_path / "catalog", tokenizer_dir=tmp_path / "tok",
            environment=tmp_path / "env", baseline=BaselineConfig(
                model="Qwen/Qwen3-0.6B", model_revision="rev", seed=1,
                endpoint="http://127.0.0.1:8000/v1"), routing=RoutingConfig(),
            runner_factory=None, variant="base", output_root=tmp_path / "out", version="v1")


def test_route_adapter_proof_checks_pilot_route_and_actual_peft_load(tmp_path, monkeypatch):
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    weight = adapter / "adapter_model.safetensors"
    weight.write_bytes(b"self-authored PEFT load fixture")
    configuration = adapter / "adapter_config.json"
    configuration.write_text(json.dumps({"peft_type": "LORA", "task_type": "CAUSAL_LM",
                                         "base_model_name_or_path": "Qwen/Qwen3-0.6B"}))
    pilot = tmp_path / "pilot-run-manifest.json"
    pilot.write_text(json.dumps({"real_model_training": True,
        "execution_scope": "FULL_PILOT", "route": "direct",
        "preflight": {"model": {"revision": "rev"}},
        "trainer": {"adapter_model_sha256": _sha(weight.read_bytes()),
                    "adapter_config_sha256": _sha(configuration.read_bytes())}}))
    config = BaselineConfig(model="Qwen/Qwen3-0.6B", model_revision="rev", seed=1,
                            endpoint="http://127.0.0.1:8000/v1")
    profile = {"repo": config.model, "revision": config.model_revision,
               "compatibility_status": "locally_verified",
               "tokenizer_config_sha256": "tok", "chat_template_sha256": "chat"}
    runner = VerifiedAdapterRunner(config, model_dir=tmp_path, profile=profile,
        environment={}, adapter_dir=adapter, pilot_manifest=pilot, expected_route="layered")
    with pytest.raises(ValueError, match="full T15 pilot"):
        runner.__enter__()

    class FakePeft:
        @staticmethod
        def from_pretrained(model, directory, *, is_trainable):
            assert model is not None and directory == adapter and is_trainable is False
            return SimpleNamespace(eval=lambda: None)

    def fake_base_enter(self):
        self.model = object()
        return self

    monkeypatch.setattr(PinnedNativeTextRunner, "__enter__", fake_base_enter)
    monkeypatch.setitem(sys.modules, "peft", SimpleNamespace(PeftModel=FakePeft))
    runner = VerifiedAdapterRunner(config, model_dir=tmp_path, profile=profile,
        environment={}, adapter_dir=adapter, pilot_manifest=pilot, expected_route="direct")
    assert runner.__enter__().execution_provenance["adapter_route"] == "direct"
    assert runner.execution_provenance["adapter_sha256"] == _sha(weight.read_bytes())


def _frozen_static_fixture(tmp_path, candidate="base"):
    report = compare(matrix_fixture(tmp_path / "matrix"))
    config = BaselineConfig(model="Qwen/Qwen3-0.6B", model_revision="rev", seed=5,
                            max_tokens=64, timeout_seconds=10,
                            endpoint="http://127.0.0.1:8000/v1")
    profile = {"repo": "Qwen/Qwen3-0.6B", "revision": "rev",
               "compatibility_status": "locally_verified"}
    profile_sha = _sha(json.dumps(profile, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":")).encode())
    for run in report["runs"].values():
        run["binding"]["profile_sha256"] = profile_sha
        run["binding"]["decoding_sha256"] = _sha(json.dumps({
            key: getattr(config, key) for key in ("temperature", "seed", "max_tokens",
                                                  "timeout_seconds")},
            ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
    report["status"] = "REVIEW_REQUIRED"  # format-only fixture, not a real human audit
    freeze = freeze_validation(report, candidate, "self-authored static guard fixture")
    gold = [{"request_sha256": "b" * 64, "source": None}]
    return report, freeze, gold, config, profile


def test_final_static_preflight_rejects_changed_config_profile_index_and_case_overlap(tmp_path):
    report, freeze, gold, config, profile = _frozen_static_fixture(tmp_path)
    _final_static_preflight(report, freeze, gold, config, profile, "index-hash", "base", None)
    changed = config.model_copy(update={"seed": 17})
    with pytest.raises(ValueError, match="model, profile, decoding"):
        _final_static_preflight(report, freeze, gold, changed, profile, "index-hash", "base", None)
    with pytest.raises(ValueError, match="model, profile, decoding"):
        _final_static_preflight(report, freeze, gold, config,
                                {**profile, "revision": "other"}, "index-hash", "base", None)
    with pytest.raises(ValueError, match="model, profile, decoding"):
        _final_static_preflight(report, freeze, gold, config, profile, "other-index", "base", None)
    with pytest.raises(ValueError, match="overlaps frozen Gold"):
        _final_static_preflight(report, freeze, [{"request_sha256": "a" * 64,
            "source": None}], config, profile, "index-hash", "base", None)


def test_final_static_preflight_hashes_both_route_adapters_before_load(tmp_path):
    report, _, gold, config, profile = _frozen_static_fixture(tmp_path, "finetuned")
    artifacts = {}
    for route in ("direct", "layered"):
        directory = tmp_path / route
        directory.mkdir()
        weight = directory / "adapter_model.safetensors"
        weight.write_bytes(("self-authored-" + route).encode())
        configuration = directory / "adapter_config.json"
        configuration.write_text("{}")
        pilot = directory / "pilot-run-manifest.json"
        pilot.write_text(json.dumps({"real_model_training": True,
            "execution_scope": "FULL_PILOT", "route": route,
            "preflight": {"model": {"revision": "rev"}},
            "trainer": {"adapter_model_sha256": _sha(weight.read_bytes()),
                        "adapter_config_sha256": _sha(configuration.read_bytes())}}))
        artifacts[route] = (directory, pilot)
        for name in ("finetuned", "finetuned_rag"):
            report["runs"][name]["binding"]["adapter_sha256"][route] = _sha(weight.read_bytes())
    freeze = freeze_validation(report, "finetuned", "self-authored adapter guard")
    _final_static_preflight(report, freeze, gold, config, profile, "index-hash",
                            "finetuned", artifacts)
    (artifacts["layered"][0] / "adapter_model.safetensors").write_bytes(b"changed")
    with pytest.raises(ValueError, match="route adapter differs"):
        _final_static_preflight(report, freeze, gold, config, profile, "index-hash",
                                "finetuned", artifacts)


def test_final_entry_checks_frozen_config_before_tokenizer_or_runner_load(tmp_path, monkeypatch):
    report, freeze, gold, config, profile = _frozen_static_fixture(tmp_path)
    gold[0]["request"] = {"mode": "retrieve_by_name", "dish_name": "self-authored final fixture"}
    report_path = tmp_path / "validation-report.json"
    freeze_path = tmp_path / "validation-freeze.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False))
    freeze_path.write_text(json.dumps(freeze, ensure_ascii=False))
    database = tmp_path / "source.sqlite"
    sqlite3.connect(database).close()
    monkeypatch.setattr(execution_module, "_gold_snapshot", lambda _: (
        gold, [{"request_sha256": gold[0]["request_sha256"], "source_id": None,
                "family_id": None, "raw_hash": None}], {"version": "gold-v1"}, "gold-hash"))
    monkeypatch.setattr(execution_module, "load_index", lambda *_: (
        [], type("Index", (), {"near_duplicate_threshold": 0.8})(),
        {"experiment_eligible": True, "purpose": "experiment",
         "gold_manifest_sha256": "gold-hash", "query_count": 100,
         "catalog_sha256": "catalog", "documents_sha256": "index-hash"}))
    reached = []

    def should_not_load(*_args):
        reached.append(True)
        raise AssertionError("model/tokenizer was loaded before frozen configuration check")

    monkeypatch.setattr(execution_module, "load_pinned_tokenizer", should_not_load)
    with pytest.raises(ValueError, match="model, profile, decoding"):
        run_paired_ablation(stage="final", database=database, pack_dirs=None,
            review_files=None, gold_dir=tmp_path / "gold", index_dir=tmp_path / "index",
            catalog=tmp_path / "catalog", tokenizer_dir=tmp_path / "tok",
            environment=tmp_path / "env", baseline=config.model_copy(update={"seed": 17}),
            routing=RoutingConfig(), runner_factory=should_not_load, variant="base",
            output_root=tmp_path / "out", version="v1", validation_report=report_path,
            validation_freeze=freeze_path, profile=profile)
    assert reached == []
