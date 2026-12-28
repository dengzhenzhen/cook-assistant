"""Independent T16 consumer checks; every prediction and decision is self-authored."""

import copy
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from recipe_distillation import ablation
from recipe_distillation.ablation import GROUPS, VERSION, assess_final, compare, freeze_validation
from recipe_distillation.evaluation import evaluate_one
from recipe_distillation.metrics_provenance import rules_provenance
from recipe_distillation.rag_routing import CONTEXT_PROMPT_SHA256
from recipe_distillation.training_protocol import PROMPT_SHA256, messages


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _case(name):
    return {"request_sha256": _sha(name), "source": None,
            "request": {"mode": "retrieve_by_name", "dish_name": name},
            "strata": ["insufficient"], "challenge_tags": ["unseen_name"],
            "final": {"kind": "non_success", "expected_status": "insufficient_information",
                      "expected_error_code": "source_not_found", "metrics": {
                          "ingredient_entities": [], "quantity_units": [], "durations": [],
                          "critical_edges": []}}}


def _write_matrix(tmp_path, *, stage="validation"):
    config = {"model": "Qwen/Qwen3-0.6B", "model_revision": "fixed-model-revision", "temperature": 0,
              "seed": 7, "max_tokens": 64, "timeout_seconds": 10}
    decoding = _sha({key: config[key] for key in (
        "temperature", "seed", "max_tokens", "timeout_seconds")})
    gold = [_case("自编无源甲"), _case("自编无源乙")]
    content = json.dumps({"contract_version": "1.0", "status": "insufficient_information",
                          "error_code": "source_not_found", "recipe": None})
    spec = {"version": VERSION, "stage": stage, "runs": {}}
    backend_sha = hashlib.sha256((Path(__file__).resolve().parents[2] /
                                  "src/recipe_distillation/native_baseline.py").read_bytes()).hexdigest()
    tokenizer = {"self_authored_tokenizer": True}
    for group in GROUPS:
        directory = tmp_path / group
        directory.mkdir(parents=True)
        rag = group.endswith("rag")
        policy = "rag_index" if rag else "request_only_base"
        adapter = ({"direct": "adapter-direct", "layered": "adapter-layered"}
                   if group.startswith("finetuned") else None)
        binding = {"dataset_role": stage, "dataset_sha256": f"{stage}-snapshot-sha",
                   "base_model_revision": config["model_revision"],
                   "backend_sha256": backend_sha, "profile_sha256": "self-authored-profile",
                   "tokenizer_sha256": _sha(tokenizer),
                   "prompt_sha256": CONTEXT_PROMPT_SHA256 if rag else PROMPT_SHA256,
                   "decoding_sha256": decoding, "model_input_policy": policy,
                   "adapter_sha256": adapter,
                   "index_sha256": "index-sha" if rag else None}
        files = {}
        for route in ("direct", "layered"):
            rows = []
            for index, reference in enumerate(gold):
                row = evaluate_one(reference, None, route, lambda *_: {
                    "content": content, "usage": {"prompt_tokens": 10,
                                                   "completion_tokens": index + 2},
                    "latency_ms": 10.0 + index, "finish_reason": "stop"})
                row["input_policy"] = policy
                row["request"] = reference["request"]
                row["response_model"] = config["model"]
                prompt_sha = _sha(messages(reference["request"], None, route))
                row["execution"] = {"model_messages_sha256": prompt_sha,
                                    "prompt_token_ids_sha256": "a" * 64,
                                    "prompt_token_count": 10}
                if rag:
                    row["routing"] = {"retrieval_latency_ms": 3.0,
                                      "model_messages_sha256": prompt_sha}
                if group == "base_rag" and index == 1:
                    row["usage"] = None
                    row["latency_ms"] = None
                rows.append(row)
            name = ("rag_" if rag else "") + route + ".jsonl"
            data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
            (directory / name).write_bytes(data)
            files[name] = {"count": len(rows), "sha256": hashlib.sha256(data).hexdigest()}
        executions = {route: {"status": "VERIFIED_NATIVE_TEXT_EXECUTION",
                             "backend": "transformers_native_text", "runner_sha256": backend_sha,
                             "model": config["model"], "revision": config["model_revision"],
                             "profile_sha256": "self-authored-profile",
                             **({"adapter_sha256": adapter[route], "adapter_route": route,
                                 "pilot_manifest_sha256": "self-authored-pilot"}
                                if adapter else {})} for route in ("direct", "layered")}
        manifest = {"rules_provenance": rules_provenance(), "ablation_binding": binding,
                    "execution_by_route": executions, "tokenizer": tokenizer,
                    "case_count": len(gold), "files": files,
                    "baseline_config" if rag else "config": config,
                    "routing_version" if rag else "evaluation_version": "self-authored-v1"}
        if stage == "validation":
            manifest["validation_evidence"] = {"version": "t16-validation-input-1",
                                               "dataset_sha256": binding["dataset_sha256"],
                                               "case_count": len(gold)}
        else:
            manifest["gold_manifest_sha256"] = binding["dataset_sha256"]
        if rag:
            manifest["index_documents_sha256"] = "index-sha"
        if group.startswith("finetuned"):
            manifest["adapter_sha256"] = adapter
        (directory / "manifest.json").write_text(json.dumps(manifest))
        spec["runs"][group] = {"directory": str(directory)}
    return spec, gold


def _edit_manifest(directory, change):
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text())
    change(manifest)
    path.write_text(json.dumps(manifest))


def test_matrix_keeps_four_groups_routes_fixed_n_and_unknown_latency(tmp_path):
    spec, _gold = _write_matrix(tmp_path)
    report = compare(spec)
    assert report["status"] == "BLOCKED" and report["winner"] is None
    assert set(report["runs"]) == set(GROUPS)
    assert report["case_count"] == 2 and len(report["paired"]) == 4
    assert report["small_sample_limit"] is True
    for group in GROUPS:
        for route in ("direct", "layered"):
            assert report["summaries"][group][route]["overall"]["population"]["N"] == 2
    assert report["summaries"]["base"]["direct"]["overall"]["final"][
        "ingredient_entities"]["f1"]["value"] is None
    rag = report["latency_and_length"]["base_rag"]["direct"]
    assert rag["total_latency_ms"]["N"] == 2
    assert (rag["total_latency_ms"]["known"], rag["total_latency_ms"]["missing"]) == (1, 1)
    assert (rag["output_tokens"]["known"], rag["output_tokens"]["missing"]) == (1, 1)
    assert all(code.startswith("source_support_audit_incomplete:")
               for code in report["blockers"])
    with pytest.raises(ValueError, match="validation evidence"):
        freeze_validation(report, "base", "synthetic choice cannot pass audit")


def test_matrix_rejects_missing_group_and_config_or_row_drift(tmp_path):
    spec, _gold = _write_matrix(tmp_path)
    missing = copy.deepcopy(spec)
    missing["runs"].pop("finetuned_rag")
    with pytest.raises(ValueError, match="exactly four groups"):
        compare(missing)
    _edit_manifest(tmp_path / "base_rag", lambda m: m["baseline_config"].update(seed=8))
    with pytest.raises(ValueError, match="binding differs|decoding configuration"):
        compare(spec)

    other = tmp_path / "other"
    spec, _gold = _write_matrix(other)
    direct = other / "finetuned/direct.jsonl"
    rows = [json.loads(line) for line in direct.read_text().splitlines()]
    rows[0]["gold"]["expected_error_code"] = "changed-reference"
    data = "".join(json.dumps(row) + "\n" for row in rows).encode()
    direct.write_bytes(data)
    _edit_manifest(other / "finetuned", lambda m: m["files"]["direct.jsonl"].update(
        sha256=hashlib.sha256(data).hexdigest()))
    with pytest.raises(ValueError, match="matrix rows differ"):
        compare(spec)


def _freeze_and_final():
    binding = {"dataset_role": "validation", "dataset_sha256": "validation-sha",
               "base_model_revision": "rev", "backend_sha256": "backend",
               "profile_sha256": "profile", "tokenizer_sha256": "tokenizer",
               "prompt_sha256": "prompt", "decoding_sha256": "decoding",
               "model_input_policy": "request_only_base", "adapter_sha256": None,
               "index_sha256": None}
    validation = {"version": VERSION, "stage": "validation", "status": "REVIEW_REQUIRED",
                  "dataset_sha256": "validation-sha", "paired": [{"case_id": "val-only"}],
                  "runs": {"base": {"manifest_sha256": "validation-run-sha",
                                    "binding": binding}}}
    freeze = freeze_validation(validation, "base", "synthetic reviewer choice")
    final_binding = {**binding, "dataset_role": "final", "dataset_sha256": "gold-sha"}
    final = {"version": VERSION, "stage": "final", "dataset_sha256": "gold-sha",
             "runs": {group: {"binding": dict(final_binding)} for group in GROUPS},
             "paired": [{"case_id": "gold-only"}], "blockers": ["no_real_human_audit"]}
    return freeze, final


def test_final_accepts_distinct_dataset_binding_but_rejects_overlap_and_config_change(monkeypatch):
    freeze, final = _freeze_and_final()
    monkeypatch.setattr(ablation, "_candidate_quality", lambda *_: {})
    assert assess_final(final, freeze)["status"] == "BLOCKED"
    reused = copy.deepcopy(final)
    reused["dataset_sha256"] = freeze["validation_dataset_sha256"]
    with pytest.raises(ValueError, match="dataset overlap"):
        assess_final(reused, freeze)
    overlap = copy.deepcopy(final)
    overlap["paired"][0]["case_id"] = "val-only"
    with pytest.raises(ValueError, match="case overlap"):
        assess_final(overlap, freeze)
    changed = copy.deepcopy(final)
    changed["runs"]["base"]["binding"]["prompt_sha256"] = "new-prompt"
    with pytest.raises(ValueError, match="configuration changed"):
        assess_final(changed, freeze)


def test_final_matrix_checks_gold_label_mode_and_slice_even_if_all_arms_agree(tmp_path,
                                                                                monkeypatch):
    from recipe_distillation import model_comparison

    spec, gold = _write_matrix(tmp_path, stage="final")
    spec["gold_dir"] = str(tmp_path / "gold")
    rows = [json.loads(line) for line in (tmp_path / "base/direct.jsonl").read_text().splitlines()]
    case_ids = [row["request_id"] for row in rows]
    monkeypatch.setattr(model_comparison, "_case_ids", lambda _: case_ids)
    monkeypatch.setattr(ablation, "_gold_snapshot", lambda _: (
        gold, [], {"version": "synthetic-gold"}, "final-snapshot-sha"))
    for group in GROUPS:
        _edit_manifest(tmp_path / group, lambda m: m.update(
            gold_manifest_sha256="final-snapshot-sha", gold_version="synthetic-gold"))
    assert compare(spec)["case_count"] == 2
    for field in ("label", "mode", "stratum"):
        changed = copy.deepcopy(gold)
        if field == "label":
            changed[0]["final"]["expected_error_code"] = "changed-label"
        elif field == "mode":
            changed[0]["request"]["mode"] = "extract_text"
        else:
            changed[0]["strata"] = ["normal"]
        monkeypatch.setattr(ablation, "_gold_snapshot", lambda _, data=changed: (
            data, [], {"version": "synthetic-gold"}, "final-snapshot-sha"))
        with pytest.raises(ValueError, match="reference differs from frozen Gold"):
            compare(spec)


def test_cli_fails_missing_group_without_creating_report(tmp_path):
    spec, _gold = _write_matrix(tmp_path)
    spec["runs"].pop("base_rag")
    spec_file = tmp_path / "matrix-spec.json"
    spec_file.write_text(json.dumps(spec))
    output = tmp_path / "out/matrix.json"
    script = Path(__file__).resolve().parents[2] / "scripts/ablation.py"
    result = subprocess.run([sys.executable, str(script), "matrix", "--spec", str(spec_file),
                             "--output", str(output)], capture_output=True, text=True,
                            check=False)
    assert result.returncode == 2
    assert "exactly four groups" in result.stderr
    assert not output.exists()


def test_old_b36_revision_rejected_distinct_validation_final_dataset_bindings(tmp_path,
                                                                                monkeypatch):
    # Load the committed old implementation as a sibling module, without testing DEV WIP.
    import subprocess as commands

    old_source = commands.run(["git", "show", "b36f4c9:finetuning/src/recipe_distillation/ablation.py"],
                              capture_output=True, text=True, check=True).stdout
    old_path = tmp_path / "old_ablation.py"
    old_path.write_text(old_source)
    spec = importlib.util.spec_from_file_location("recipe_distillation.qa_old_ablation", old_path)
    old_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old_module)
    freeze, final = _freeze_and_final()
    monkeypatch.setattr(old_module, "_candidate_quality", lambda *_: {})
    with pytest.raises(ValueError, match="candidate|binding|configuration"):
        old_module.assess_final(final, freeze)
