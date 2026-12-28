"""Self-authored fixed-case T17 metric comparisons; no model quality evidence."""

import hashlib
import json
from pathlib import Path

import pytest
import transformers

import recipe_distillation.t17_regression as regression
from recipe_distillation.evaluation import evaluate_one
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.t17_export import EXPORT_VERSION
from recipe_distillation.training_protocol import messages


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture(tmp_path, monkeypatch):
    gold = {"request_sha256": "b" * 64, "source": None,
            "request": {"mode": "retrieve_by_name", "dish_name": "自编无来源菜"},
            "strata": ["insufficient"], "challenge_tags": [],
            "final": {"kind": "non_success", "expected_status": "insufficient_information",
                      "expected_error_code": "source_not_found", "metrics": {
                          "ingredient_entities": [], "quantity_units": [], "durations": [],
                          "critical_edges": []}}}
    monkeypatch.setattr(regression, "_gold_snapshot", lambda _: (
        [gold], [], {"version": "self-authored-v1"}, "gold-hash"))
    export_dir = tmp_path / "export"
    (export_dir / "merged_hf").mkdir(parents=True)
    merged = export_dir / "merged_hf/model.safetensors"
    merged.write_bytes(b"self-authored merged weights")
    adapter_sha = sha(b"self-authored adapter")
    (export_dir / "manifest.json").write_text(json.dumps({
        "export_version": EXPORT_VERSION, "gold_manifest_sha256": "gold-hash",
        "route": "direct",
        "inference_binding": {"dataset_sha256": "gold-hash",
                              "base_model_revision": "revision",
                              "decoding_sha256": "decode", "prompt_sha256": "prompt",
                              "tokenizer_sha256": "tokenizer",
                              "model_input_policy": "request_only_base"},
        "adapter": {"files": {"adapter_model.safetensors": {"sha256": adapter_sha}}},
        "merged_weight_sha256": sha(merged.read_bytes())}))
    refusal = json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                          "error_code": "source_not_found", "recipe": None})
    directories = {}
    for stage, artifact in (("adapter", adapter_sha), ("merged", sha(merged.read_bytes()))):
        directory = tmp_path / stage
        directory.mkdir()
        files = {}
        for route in ("direct",):
            chat = messages(gold["request"], None, route)
            row = evaluate_one(gold, None, route, lambda *_: {
                "content": refusal, "execution": {"model_messages_sha256": sha(json.dumps(
                    chat, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()),
                    "prompt_token_ids_sha256": "a" * 64, "prompt_token_count": 1}})
            row["request"] = gold["request"]
            row["input_policy"] = "request_only_base"
            data = (json.dumps(row, ensure_ascii=False) + "\n").encode()
            path = directory / f"{route}.jsonl"
            path.write_bytes(data)
            files[path.name] = {"count": 1, "sha256": sha(data)}
        manifest = {"rules_provenance": rules_provenance(), "gold_manifest_sha256": "gold-hash",
                    "gold_version": "self-authored-v1", "case_count": 1, "files": files,
                    "t17_execution": {"stage": stage, "route": "direct",
                        "evidence_scope": "REAL_LOCAL_EXECUTION", "artifact_sha256": artifact,
                        "runner_sha256": sha(Path(regression.__file__).with_name(
                            "t17_stage_run.py").read_bytes()),
                        "model_revision": "revision", "non_thinking": True,
                        "backend": "transformers_native_text", "decoding_sha256": "decode",
                        "prompt_sha256": "prompt", "tokenizer_sha256": "tokenizer"}}
        (directory / "manifest.json").write_text(json.dumps(manifest))
        directories[stage] = directory
    return export_dir, directories


def test_stage_comparison_keeps_missing_human_source_audits_blocked(tmp_path, monkeypatch):
    export_dir, directories = fixture(tmp_path, monkeypatch)
    report = regression.compare_stages(stage_pair="adapter_to_merged",
        left_dir=directories["adapter"], right_dir=directories["merged"],
        left_reviews=None, right_reviews=None, gold_dir=tmp_path / "gold",
        export_dir=export_dir)
    assert report["status"] == "BLOCKED" and report["winner"] is None
    assert report["case_count"] == 1 and len(report["issues"]) == 2
    assert report["deltas"]["direct"]["raw_json"]["delta"] == 0
    assert report["summaries"]["merged"]["direct"]["overall"]["population"]["N"] == 1


def test_t23_stage_comparison_reads_its_execution_manifest(tmp_path, monkeypatch):
    from recipe_distillation.t23_export import EXPORT_VERSION as T23_EXPORT_VERSION
    from recipe_distillation.t23_regression import (
        REGRESSION_VERSION as T23_REGRESSION_VERSION,
    )
    from recipe_distillation.t23_regression import compare_stages as compare_t23_stages

    export_dir, directories = fixture(tmp_path, monkeypatch)
    export_path = export_dir / "manifest.json"
    export = json.loads(export_path.read_text())
    export["export_version"] = T23_EXPORT_VERSION
    export_path.write_text(json.dumps(export))
    for directory in directories.values():
        manifest_path = directory / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        execution = manifest.pop("t17_execution")
        execution["runner_sha256"] = sha(Path(regression.__file__).with_name(
            "t23_stage_run.py").read_bytes())
        manifest["t23_execution"] = execution
        manifest_path.write_text(json.dumps(manifest))
    report = compare_t23_stages(stage_pair="adapter_to_merged",
        left_dir=directories["adapter"], right_dir=directories["merged"],
        left_reviews=None, right_reviews=None, gold_dir=tmp_path / "gold",
        export_dir=export_dir)
    assert report["regression_version"] == T23_REGRESSION_VERSION
    assert report["status"] == "BLOCKED"
    assert report["case_count"] == 1
    assert report["summaries"]["adapter"]["direct"]["overall"]["population"]["N"] == 1


def test_stage_comparison_rejects_rehashed_but_wrong_case_or_decoding(tmp_path, monkeypatch):
    export_dir, directories = fixture(tmp_path, monkeypatch)
    directory = directories["merged"]
    row_path = directory / "direct.jsonl"
    row = json.loads(row_path.read_text())
    row["request_id"] = "other"
    data = (json.dumps(row) + "\n").encode()
    row_path.write_bytes(data)
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"][row_path.name]["sha256"] = sha(data)
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="frozen Gold identities"):
        regression.compare_stages(stage_pair="adapter_to_merged",
            left_dir=directories["adapter"], right_dir=directory,
            left_reviews=None, right_reviews=None, gold_dir=tmp_path / "gold",
            export_dir=export_dir)
    row = json.loads(row_path.read_text())
    row["request_id"] = json.loads((directories["adapter"] / "direct.jsonl").read_text())[
        "request_id"]
    data = (json.dumps(row) + "\n").encode()
    row_path.write_bytes(data)
    manifest["files"][row_path.name]["sha256"] = sha(data)
    manifest["t17_execution"]["decoding_sha256"] = "changed"
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="pinned runtime/Gold evidence"):
        regression.compare_stages(stage_pair="adapter_to_merged",
            left_dir=directories["adapter"], right_dir=directory,
            left_reviews=None, right_reviews=None, gold_dir=tmp_path / "gold",
            export_dir=export_dir)


def test_gguf_snapshot_replays_prompt_and_rejects_rehashed_wrong_response_prompt(
        tmp_path, monkeypatch):
    export_dir, directories = fixture(tmp_path, monkeypatch)
    model_dir = tmp_path / "pinned-tokenizer"
    model_dir.mkdir()
    tokenizer_file = model_dir / "tokenizer_config.json"
    tokenizer_file.write_text("self-authored tokenizer fixture")
    f16 = export_dir / "f16.gguf"
    f16.write_bytes(b"self-authored gguf fixture")
    export_path = export_dir / "manifest.json"
    export_manifest = json.loads(export_path.read_text())
    export_manifest["f16"] = {"sha256": sha(f16.read_bytes())}
    export_manifest["model"] = {"files": {tokenizer_file.name: {
        "sha256": sha(tokenizer_file.read_bytes())}}}
    export_path.write_text(json.dumps(export_manifest))
    directory = tmp_path / "f16"
    directory.mkdir()

    class Tokenizer:
        def apply_chat_template(self, _chat, *, tokenize, **_kwargs):
            return [1, 2] if tokenize else "self-authored rendered prompt"

    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained", lambda *_a, **_k:
                        Tokenizer())
    source_row = directories["merged"] / "direct.jsonl"
    row = json.loads(source_row.read_text())
    prompt_sha = sha(b"self-authored rendered prompt")
    row["execution"].update({"prompt_sha256": prompt_sha,
                             "server_prompt_sha256": prompt_sha,
                             "prompt_token_count_local": 2})
    row_data = (json.dumps(row, ensure_ascii=False) + "\n").encode()
    (directory / "direct.jsonl").write_bytes(row_data)
    manifest = json.loads((directories["merged"] / "manifest.json").read_text())
    manifest["t17_execution"].update({"stage": "f16", "backend": "llama_server_local",
        "artifact_sha256": sha(f16.read_bytes()), "model_dir": str(model_dir)})
    manifest["files"]["direct.jsonl"] = {"count": 1, "sha256": sha(row_data)}
    (directory / "manifest.json").write_text(json.dumps(manifest))
    report = regression.compare_stages(stage_pair="merged_to_f16",
        left_dir=directories["merged"], right_dir=directory, left_reviews=None,
        right_reviews=None, gold_dir=tmp_path / "gold", export_dir=export_dir)
    assert report["status"] == "BLOCKED"
    row["execution"]["server_prompt_sha256"] = "0" * 64
    changed_data = (json.dumps(row, ensure_ascii=False) + "\n").encode()
    (directory / "direct.jsonl").write_bytes(changed_data)
    manifest["files"]["direct.jsonl"]["sha256"] = sha(changed_data)
    (directory / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="persisted GGUF prompt differs"):
        regression.compare_stages(stage_pair="merged_to_f16",
            left_dir=directories["merged"], right_dir=directory, left_reviews=None,
            right_reviews=None, gold_dir=tmp_path / "gold", export_dir=export_dir)
