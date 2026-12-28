"""Self-authored offline pairing tests; no target CPU or cash evidence."""

import json
from pathlib import Path

import pytest

from recipe_distillation import t23_capacity
from recipe_distillation.t18_benchmark import BenchmarkConfig


def _fixture(tmp_path: Path, monkeypatch):
    budget = tmp_path / "budget.json"
    budget.write_text("{}")
    workload = tmp_path / "workload.jsonl"
    workload.write_text(json.dumps({"id": "fixture", "input_bucket": "short",
        "output_bucket": "short", "prompt": "自编", "minimum_input_tokens": 1,
        "maximum_input_tokens": 10, "minimum_output_tokens": 1,
        "maximum_output_tokens": 8}, ensure_ascii=False) + "\n")
    strict_export, comparison_export = tmp_path / "strict-export", tmp_path / "comparison-export"
    strict_run, comparison_run = tmp_path / "strict-run", tmp_path / "comparison-run"
    for directory in (strict_export, comparison_export, strict_run, comparison_run):
        directory.mkdir()
    strict_pilot, comparison_pilot = tmp_path / "strict-pilot.json", tmp_path / "comparison-pilot.json"
    for path in (strict_pilot, comparison_pilot):
        path.write_text("{}")
    model = tmp_path / "model.gguf"
    model.write_bytes(b"SIMULATED")
    selection = tmp_path / "selection.json"
    selection.write_text("{}")
    database = tmp_path / "db.sqlite"
    rate_card = tmp_path / "rate.json"
    database.write_bytes(b"SIMULATED")
    rate_card.write_text("{}")
    for directory, repo, pilot in ((strict_export, "Qwen/Qwen3-0.6B", strict_pilot),
                                   (comparison_export, "Qwen/Qwen3.5-0.8B", comparison_pilot)):
        (directory / "manifest.json").write_text(json.dumps({"model": {"repo": repo},
            "route": "direct", "gold_manifest_sha256": "gold", "adapter": {
                "pilot_manifest_sha256": t23_capacity._file_sha(pilot),
                "files": {"adapter_model.safetensors": {"sha256": "adapter"}}}}))
    config = BenchmarkConfig.model_validate({"scope": "engineering_only",
        "server": tmp_path / "server", "server_sha256": "a" * 64,
        "llama_cpp_source": tmp_path, "llama_cpp_revision": "b" * 40,
        "model": model, "model_sha256": "c" * 64, "workload": workload,
        "profiles": [{"threads": 2, "context_tokens": 512, "max_output_tokens": 8}],
        "trials_per_cell": 30, "t17_export_dir": strict_export})
    hardware = {key: "SIMULATED" for key in t23_capacity.HARDWARE}
    metric = {"p50": 1.0, "p95": 2.0}
    group = {"key": {"case_id": "fixture", "phase": "cold", "concurrency": 1},
             "attempts": 30, "coverage": "COMPLETE",
             "counts": {"success": 30, "timeout": 0, "failed": 0},
             **{name: metric for name in (
                 "total_latency_ms_all_terminals", "ttft_ms", "peak_rss_bytes",
                 "prompt_tokens_per_second", "decode_tokens_per_second", "client_queue_ms",
                 "server_queue_ms")}}
    report = {"config": config.model_dump(mode="json"),
              "workload_sha256": t23_capacity._workload(workload,
                  require_output_upper=True)[1],
              "hardware": hardware, "summary": {"groups": [group]},
              "target_gate": {"targets": {}}}
    for directory in (strict_run, comparison_run):
        (directory / "manifest.json").write_text(json.dumps(report))
        (directory / "raw.jsonl").write_text("")
        (directory / "warmup.jsonl").write_text("")
    (comparison_run / "t23-target.json").write_text("{}")
    approval = tmp_path / "comparison-approval.json"
    approval.write_text("{}")
    strict_spec = tmp_path / "strict-spec.json"
    comparison_spec = tmp_path / "comparison-spec.json"
    strict_spec.write_text("{}")
    comparison_spec.write_text("{}")
    selected = {"strict_0_6b": strict_pilot, "comparison_0_8b": comparison_pilot}
    matrix = {"stage": "final", "status": "REVIEW_REQUIRED", "blockers": [],
              "dataset_sha256": "gold",
              "trial_evidence": {"approval_sha256": t23_capacity._file_sha(approval),
                  "trial_receipts": {model: {route: {
                      "pilot_manifest_sha256": t23_capacity._file_sha(pilot),
                      "adapter_model_sha256": "adapter",
                      "adapter_config_sha256": "config"}
                      for route in ("direct", "layered")}
                      for model, pilot in selected.items()}}}
    matrix_path = tmp_path / "matrix.json"
    matrix_path.write_text(json.dumps(matrix))
    comparison_export_path = comparison_export / "manifest.json"
    comparison_export_value = json.loads(comparison_export_path.read_text())
    comparison_export_value["matrix"] = {
        "report_sha256": t23_capacity._file_sha(matrix_path),
        "strict_spec_sha256": t23_capacity._file_sha(strict_spec),
        "comparison_spec_sha256": t23_capacity._file_sha(comparison_spec),
        "approval_sha256": t23_capacity._file_sha(approval)}
    comparison_export_path.write_text(json.dumps(comparison_export_value))
    evidence_path = tmp_path / "comparison-evidence.json"
    evidence_path.write_text(json.dumps({"strict_spec": str(strict_spec),
        "comparison_spec": str(comparison_spec), "matrix_report": str(matrix_path),
        "index_dir": str(tmp_path / "index"), "approval_path": str(approval),
        "pilot_paths": {model: {"direct": str(pilot),
                                  "layered": str(tmp_path / f"{model}-layered.json")}
                        for model, pilot in selected.items()}}))
    monkeypatch.setattr(t23_capacity, "compare_four_arm_matrices", lambda *_a, **_k: matrix)
    monkeypatch.setattr(t23_capacity, "verify_target_report", lambda *_: report)
    monkeypatch.setattr(t23_capacity, "verify_report", lambda *_a, **_k: {
        "status": "REVIEW_REQUIRED_TARGET_MEASURED",
        "budget_sha256": t23_capacity._file_sha(budget)})
    monkeypatch.setattr(t23_capacity, "_verify_planned_cells", lambda *_: None)
    monkeypatch.setattr(t23_capacity, "verify_real_pilot_artifacts", lambda *_a, **_k: {
        "adapter_model_sha256": "adapter", "adapter_config_sha256": "config"})
    monkeypatch.setattr(t23_capacity, "reconcile_training", lambda *_: {
        "status": "RESOURCE_MEASURED_CASH_UNKNOWN", "elapsed_seconds": "1",
        "estimated_rental_usd": "0.1", "invoice_declared_usd": None})
    monkeypatch.setattr(t23_capacity, "reconcile", lambda *_: {
        "status": "NO_LIVE_ATTEMPTS", "input_sha256": {}, "summary": {
            "invoice_verified_usd": "0", "all_in_unit_cost_usd": None}})
    return {"strict_run": strict_run, "strict_export": strict_export,
            "strict_model": model, "comparison_run": comparison_run,
            "comparison_export": comparison_export, "comparison_selection": selection,
            "budget": budget, "strict_pilot": strict_pilot,
            "comparison_pilot": comparison_pilot, "database": database,
            "rate_card": rate_card, "comparison_evidence": evidence_path}


def test_capacity_pair_keeps_cash_unknown_and_no_winner(tmp_path, monkeypatch):
    paths = _fixture(tmp_path, monkeypatch)
    report = t23_capacity.compare(**paths)
    assert report["status"] == "REVIEW_REQUIRED_NO_WINNER"
    assert report["winner"] is None and len(report["cpu_cells"]) == 1
    assert report["cost"]["deployment_cash_usd"] is None
    assert report["cost"]["cash_per_automatic_success_usd"] is None


def test_capacity_pair_rejects_changed_workload_or_route(tmp_path, monkeypatch):
    paths = _fixture(tmp_path, monkeypatch)
    comparison = json.loads((paths["comparison_run"] / "manifest.json").read_text())
    comparison["workload_sha256"] = "wrong"
    (paths["comparison_run"] / "manifest.json").write_text(json.dumps(comparison))
    with pytest.raises(ValueError, match="workload"):
        t23_capacity.compare(**paths)
    comparison["workload_sha256"] = json.loads((paths["strict_run"] / "manifest.json").read_text())[
        "workload_sha256"]
    (paths["comparison_run"] / "manifest.json").write_text(json.dumps(comparison))
    export_path = paths["comparison_export"] / "manifest.json"
    export = json.loads(export_path.read_text())
    export["route"] = "layered"
    export_path.write_text(json.dumps(export))
    with pytest.raises(ValueError, match="route"):
        t23_capacity.compare(**paths)


def test_capacity_pair_rejects_different_server_binary(tmp_path, monkeypatch):
    paths = _fixture(tmp_path, monkeypatch)
    manifest = paths["comparison_run"] / "manifest.json"
    report = json.loads(manifest.read_text())
    report["config"]["server_sha256"] = "d" * 64
    report["server_sha256"] = "d" * 64
    manifest.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="server binary"):
        t23_capacity.compare(**paths)


def test_capacity_pair_requires_recomputed_shared_trial_approval(tmp_path, monkeypatch):
    paths = _fixture(tmp_path, monkeypatch)
    evidence = paths.pop("comparison_evidence")
    with pytest.raises(ValueError, match="comparison approval is absent"):
        t23_capacity.compare(**paths)
    paths["comparison_evidence"] = evidence
    value = json.loads(evidence.read_text())
    value["pilot_paths"]["comparison_0_8b"]["direct"] = str(tmp_path / "other-pilot.json")
    evidence.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="selected route pilot differs"):
        t23_capacity.compare(**paths)
