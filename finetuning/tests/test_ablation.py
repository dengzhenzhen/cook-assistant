"""Self-authored T16 report fixtures; never evidence of a real experiment."""

import hashlib
import json

import pytest

from recipe_distillation.ablation import GROUPS, VERSION, assess_final, compare, freeze_validation
from recipe_distillation.evaluation import evaluate_one
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.rag_routing import CONTEXT_PROMPT_SHA256
from recipe_distillation.training_protocol import PROMPT_SHA256, messages


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _fixture(tmp_path):
    gold = {"request_sha256": "a" * 64, "source": None,
            "request": {"mode": "retrieve_by_name", "dish_name": "自编无来源菜"},
            "strata": ["insufficient"], "challenge_tags": ["unseen_name"],
            "final": {"kind": "non_success", "expected_status": "insufficient_information",
                      "expected_error_code": "source_not_found", "metrics": {
                          "ingredient_entities": [], "quantity_units": [], "durations": [],
                          "critical_edges": []}}}
    refusal = json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                          "error_code": "source_not_found", "recipe": None})
    config = {"model": "Qwen/Qwen3-0.6B", "model_revision": "rev", "temperature": 0, "seed": 5,
              "max_tokens": 64, "timeout_seconds": 10}
    decoding = _sha({key: config[key] for key in ("temperature", "seed", "max_tokens",
                                                    "timeout_seconds")})
    spec = {"version": VERSION, "stage": "validation", "runs": {}}
    for group in GROUPS:
        directory = tmp_path / group
        directory.mkdir(parents=True)
        rag = group.endswith("rag")
        runner_path = __import__("recipe_distillation.native_baseline",
                                 fromlist=["__file__"]).__file__
        backend_hash = hashlib.sha256(open(runner_path, "rb").read()).hexdigest()
        binding = {"dataset_role": "validation", "dataset_sha256": "validation-hash",
                   "base_model_revision": "rev", "backend_sha256": backend_hash,
                   "profile_sha256": "profile-hash",
                   "tokenizer_sha256": _sha({"toy": True}),
                   "prompt_sha256": CONTEXT_PROMPT_SHA256 if rag else PROMPT_SHA256,
                   "decoding_sha256": decoding,
                   "model_input_policy": "rag_index" if rag else "request_only_base",
                   "adapter_sha256": {"direct": "adapter-direct",
                                      "layered": "adapter-layered"}
                   if group.startswith("finetuned") else None,
                   "index_sha256": "index-hash" if rag else None}
        files = {}
        for route in ("direct", "layered"):
            row = evaluate_one(gold, None, route, lambda *_: {"content": refusal})
            row["request"] = gold["request"]
            row["input_policy"] = binding["model_input_policy"]
            row["usage"] = {"prompt_tokens": 10, "completion_tokens": 4}
            prompt_sha = hashlib.sha256(json.dumps(messages(gold["request"], None, route),
                ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            if rag:
                row["routing"] = {"retrieval_latency_ms": 3,
                                  "model_messages_sha256": "rag-input-hash"}
                prompt_sha = "rag-input-hash"
            row["execution"] = {"model_messages_sha256": prompt_sha,
                                "prompt_token_ids_sha256": "a" * 64,
                                "prompt_token_count": 10}
            row["response_model"] = config["model"]
            name = ("rag_" if rag else "") + route + ".jsonl"
            data = (json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode()
            (directory / name).write_bytes(data)
            files[name] = {"count": 1, "sha256": hashlib.sha256(data).hexdigest()}
        manifest = {"rules_provenance": rules_provenance(), "ablation_binding": binding,
                    "case_count": 1, "files": files,
                    "tokenizer": {"toy": True},
                    "validation_evidence": {"version": "t16-validation-input-1",
                                            "dataset_sha256": "validation-hash", "case_count": 1},
                    "execution_by_route": {route: {
                        "status": "VERIFIED_NATIVE_TEXT_EXECUTION",
                        "backend": "transformers_native_text",
                        "runner_sha256": backend_hash,
                        "profile_sha256": "profile-hash",
                        "model": config["model"], "revision": "rev",
                        **({"adapter_sha256": "adapter-" + route,
                            "adapter_route": route,
                            "pilot_manifest_sha256": "pilot-" + route}
                           if group.startswith("finetuned") else {})}
                        for route in ("direct", "layered")},
                    "baseline_config" if rag else "config": config}
        manifest["routing_version" if rag else "evaluation_version"] = "fixture"
        if rag:
            manifest["index_documents_sha256"] = "index-hash"
        if group.startswith("finetuned"):
            manifest["adapter_sha256"] = binding["adapter_sha256"]
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        spec["runs"][group] = {"directory": str(directory)}
    return spec


def test_matrix_pairs_four_groups_and_preserves_missing_audit(tmp_path):
    report = compare(_fixture(tmp_path))
    assert report["status"] == "BLOCKED" and report["winner"] is None
    assert report["case_count"] == 1 and len(report["paired"]) == 2
    assert report["paired"][0]["groups"]["base_rag"]["total_latency_ms"] is None
    assert report["summaries"]["base"]["direct"]["overall"]["population"]["N"] == 1
    with pytest.raises(ValueError, match="validation evidence"):
        freeze_validation(report, "base", "self-authored fixture")


def test_matrix_rejects_changed_gold_case_and_uncontrolled_decoding(tmp_path):
    spec = _fixture(tmp_path)
    path = tmp_path / "finetuned" / "direct.jsonl"
    row = json.loads(path.read_text())
    row["request_id"] = "different"
    data = (json.dumps(row) + "\n").encode()
    path.write_bytes(data)
    manifest_path = tmp_path / "finetuned" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["direct.jsonl"]["sha256"] = hashlib.sha256(data).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="A/B case identity"):
        compare(spec)
    spec = _fixture(tmp_path / "again")
    manifest_path = tmp_path / "again" / "base_rag" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["baseline_config"]["seed"] = 9
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="binding differs"):
        compare(spec)


def test_route_specific_adapters_must_match_between_rag_arms(tmp_path):
    spec = _fixture(tmp_path)
    manifest_path = tmp_path / "finetuned_rag" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["execution_by_route"]["layered"]["adapter_sha256"] = "other-layered"
    manifest["adapter_sha256"]["layered"] = "other-layered"
    manifest["ablation_binding"]["adapter_sha256"]["layered"] = "other-layered"
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="different adapters"):
        compare(spec)


def test_freeze_is_explicit_and_final_cannot_reuse_validation_dataset():
    report = {"version": VERSION, "stage": "validation", "status": "REVIEW_REQUIRED",
              "dataset_sha256": "validation", "paired": [{"case_id": "validation-case"}],
              "runs": {"base": {
                  "manifest_sha256": "run", "binding": {"model": "base"}}}}
    freeze = freeze_validation(report, "base", "Validation decision, not a Gold score")
    assert freeze["candidate"] == "base"
    final = {"version": VERSION, "stage": "final", "dataset_sha256": "validation",
             "runs": {group: {"binding": {"model": "base"}} for group in GROUPS},
             "blockers": []}
    with pytest.raises(ValueError, match="overlap"):
        assess_final(final, freeze)
    final["dataset_sha256"] = "different-gold"
    freeze["reason"] = "tampered"
    with pytest.raises(ValueError, match="invalid freeze"):
        assess_final(final, freeze)


def test_final_uses_distinct_dataset_with_frozen_candidate_configuration(tmp_path, monkeypatch):
    from recipe_distillation import ablation

    spec = _fixture(tmp_path)
    validation = compare(spec)
    # Exercise the freeze gate with the synthetic report treated as reviewed.
    validation["status"] = "REVIEW_REQUIRED"
    freeze = freeze_validation(validation, "base", "Reviewed validation")
    final_binding = {**freeze["candidate_binding"], "dataset_role": "final",
                     "dataset_sha256": "distinct-gold"}
    final = {"version": VERSION, "stage": "final", "dataset_sha256": "distinct-gold",
             "runs": {group: {"binding": final_binding} for group in GROUPS},
             "blockers": ["target_cpu_budget_not_frozen"],
             "paired": [{"case_id": validation["paired"][0]["case_id"]}]}
    monkeypatch.setattr(ablation, "_candidate_quality", lambda *_: {})
    with pytest.raises(ValueError, match="case overlap"):
        assess_final(final, freeze)
    final["paired"] = [{"case_id": "different-case"}]
    result = assess_final(final, freeze)
    assert result["status"] == "BLOCKED"
    assert result["candidate"] == "base"
    final_binding["prompt_sha256"] = "changed-prompt"
    with pytest.raises(ValueError, match="configuration changed"):
        assess_final(final, freeze)


def test_final_matrix_checks_frozen_gold_labels_even_when_all_runs_agree(tmp_path, monkeypatch):
    from recipe_distillation import ablation, model_comparison

    spec = _fixture(tmp_path)
    spec.update(stage="final", gold_dir=str(tmp_path / "gold"))
    for group in GROUPS:
        path = tmp_path / group / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["ablation_binding"].update(dataset_role="final", dataset_sha256="gold-hash")
        manifest.update(gold_manifest_sha256="gold-hash", gold_version="gold-v1")
        manifest["validation_evidence"] = None
        path.write_text(json.dumps(manifest))
    row = json.loads((tmp_path / "base/direct.jsonl").read_text())
    gold_record = {"request": row["request"], "final": dict(row["gold"]),
                   "strata": row["strata"], "challenge_tags": row["challenge_tags"]}
    monkeypatch.setattr(model_comparison, "_case_ids", lambda _: [row["request_id"]])
    monkeypatch.setattr(ablation, "_gold_snapshot",
                        lambda _: ([gold_record], [], {"version": "gold-v1"}, "gold-hash"))
    assert compare(spec)["case_count"] == 1
    gold_record["final"]["expected_error_code"] = "different-frozen-label"
    with pytest.raises(ValueError, match="reference differs from frozen Gold"):
        compare(spec)
