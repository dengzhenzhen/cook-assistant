"""T23 target gates with self-authored files; no CPU quality evidence."""

import json
from hashlib import sha256

import pytest

from recipe_distillation.t18_benchmark import BenchmarkConfig
from recipe_distillation.t23_cpu import preflight


def _fixture(tmp_path, monkeypatch):
    from recipe_distillation import t23_cpu

    server = tmp_path / "llama-server"
    model = tmp_path / "q4_k_m.gguf"
    workload = tmp_path / "workload.jsonl"
    server.write_bytes(b"SIMULATED")
    model.write_bytes(b"SIMULATED")
    workload.write_text(json.dumps({"id": "fixture", "input_bucket": "short",
        "output_bucket": "short", "prompt": "自编", "minimum_input_tokens": 1,
        "maximum_input_tokens": 100, "minimum_output_tokens": 1,
        "maximum_output_tokens": 16}, ensure_ascii=False) + "\n")
    config = BenchmarkConfig.model_validate({
        "scope": "engineering_only", "server": server, "server_sha256": "a" * 64,
        "llama_cpp_source": tmp_path, "llama_cpp_revision": "b" * 40,
        "model": model, "model_sha256": "c" * 64, "workload": workload,
        "profiles": [{"threads": 2, "context_tokens": 512,
                      "max_output_tokens": 16}], "trials_per_cell": 30})
    hardware = {"cpu_model": "Toy CPU", "physical_cores": 2,
                "isa_flags": ["toy"], "architecture": "toy", "os": "Linux",
                "physical_ram_bytes": 1000, "available_ram_bytes_at_start": 900}
    monkeypatch.setattr(t23_cpu, "t18_preflight", lambda _config: {
        "benchmark_version": "t18-cpu-1.1", "hardware": hardware,
        "workload_sha256": "d" * 64})
    monkeypatch.setattr(t23_cpu, "_validate_t01_targets", lambda _budget: {
        "target_cpu_model": "Toy CPU", "target_cpu_cores": 2,
        "target_cpu_isa": "toy", "target_os": "Linux",
        "target_physical_ram_bytes": 1000, "target_available_ram_bytes": 800,
        "llama_cpp_revision": "b" * 40, "quantization": "q4_k_m",
        "threads": 2, "concurrency": 1, "timeout_ms": 120000,
        "input_tokens": 100, "output_tokens": 16, "context_tokens": 512})
    budget = tmp_path / "budget.json"
    budget.write_text(json.dumps({"status": "frozen_before_first_training",
        "reviewer_id": "SIMULATED", "frozen_at": "2026-12-02T00:00:00Z"}))
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    (export_dir / "manifest.json").write_text("{}")
    selection = tmp_path / "selection.json"
    selection.write_text("{}")
    return config, export_dir, budget, selection


def test_t23_cpu_rejects_unreviewed_export_before_server(tmp_path, monkeypatch):
    config, export_dir, budget, selection = _fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="reviewed 0.8B export"):
        preflight(config, export_dir=export_dir, budget_path=budget,
                  selection_path=selection)


def test_t23_cpu_requires_thirty_runs_and_exact_target_host(tmp_path, monkeypatch):
    config, export_dir, budget, selection = _fixture(tmp_path, monkeypatch)
    config.trials_per_cell = 29
    with pytest.raises(ValueError, match="30 trials"):
        preflight(config, export_dir=export_dir, budget_path=budget,
                  selection_path=selection)
    config.trials_per_cell = 30
    budget.write_text("{}")
    with pytest.raises(ValueError, match="not frozen"):
        preflight(config, export_dir=export_dir, budget_path=budget,
                  selection_path=selection)


def test_t23_cpu_recomputes_every_quantization_stage(tmp_path, monkeypatch):
    from recipe_distillation import t23_cpu

    config, export_dir, budget, selection = _fixture(tmp_path, monkeypatch)
    conversions = {}
    conversion_proofs = {}
    for pair in ("adapter_to_merged", "merged_to_f16"):
        report_path = tmp_path / f"{pair}.json"
        approval_path = tmp_path / f"{pair}-approval.json"
        report_path.write_text(json.dumps({"SIMULATED": pair}))
        approval_path.write_text(json.dumps({"SIMULATED": pair}))
        report_sha = sha256(report_path.read_bytes()).hexdigest()
        approval_sha = sha256(approval_path.read_bytes()).hexdigest()
        conversions[pair] = {"report_path": str(report_path),
                             "report_sha256": report_sha,
                             "approval_path": str(approval_path),
                             "approval_sha256": approval_sha}
        conversion_proofs[pair + "_approval"] = {"report_sha256": report_sha,
                                                  "approval_sha256": approval_sha}
    monkeypatch.setattr(t23_cpu, "_approval", lambda _approval_path, _report_path,
                        pair, _export, _directory: conversion_proofs[pair + "_approval"])
    (export_dir / "manifest.json").write_text(json.dumps({**conversion_proofs,
        "export_version": t23_cpu.EXPORT_VERSION,
        "status": "QUANTIZED_PENDING_REGRESSION",
        "model": {"repo": "Qwen/Qwen3.5-0.8B"}, "route": "direct",
        "candidate": "finetuned", "quantized": {"q4_k_m": {
            "sha256": config.model_sha256}}, "converter": {
            "server_sha256": config.server_sha256,
            "llama_cpp_revision": config.llama_cpp_revision}}))
    config.model = export_dir / "q4_k_m.gguf"
    config.model.write_bytes(b"SIMULATED")
    reports = {}
    for pair in ("f16_to_q8_0", "q8_0_to_q5_k_m", "q5_k_m_to_q4_k_m"):
        path = tmp_path / f"{pair}.json"
        report = {"status": "REVIEW_REQUIRED", "issues": [], "case_count": 300,
                  "route": "direct", "artifacts": {"q4_k_m": config.model_sha256},
                  "evidence_paths": {"left_dir": str(tmp_path / "left"),
                      "right_dir": str(tmp_path / "right"), "left_reviews": None,
                      "right_reviews": None, "gold_dir": str(tmp_path / "gold"),
                      "export_dir": str(export_dir)}}
        path.write_text(json.dumps(report))
        reports[pair] = {"path": str(path), "sha256": sha256(path.read_bytes()).hexdigest()}
    monkeypatch.setattr(t23_cpu, "compare_stages", lambda **kwargs: json.loads(
        (tmp_path / f"{kwargs['stage_pair']}.json").read_text()))
    last = tmp_path / "q5_k_m_to_q4_k_m.json"
    selection.write_text(json.dumps({"selection_version": t23_cpu.VERSION,
        "status": "approved_after_t23_review", "quantization": "q4_k_m",
        "model_sha256": config.model_sha256,
        "export_manifest_sha256": sha256((export_dir / "manifest.json").read_bytes()).hexdigest(),
        "quality_report_sha256": sha256(last.read_bytes()).hexdigest(),
        "budget_sha256": sha256(budget.read_bytes()).hexdigest(),
        "reviewer_id": "SIMULATED", "approved_at": "2026-12-02T00:00:00Z",
        "conversion_reviews": conversions, "stage_reports": reports}))
    proof = preflight(config, export_dir=export_dir, budget_path=budget,
                      selection_path=selection)
    assert set(proof["target_gate"]["stage_reports"]) == set(reports)
    assert set(proof["target_gate"]["conversion_reviews"]) == {
        "adapter_to_merged", "merged_to_f16"}
    report = tmp_path / "q8_0_to_q5_k_m.json"
    report.write_text(report.read_text() + " ")
    with pytest.raises(ValueError, match="stale or unaudited"):
        preflight(config, export_dir=export_dir, budget_path=budget,
                  selection_path=selection)


def test_t23_cpu_rejects_quant_reports_without_conversion_approval(tmp_path, monkeypatch):
    config, export_dir, budget, selection = _fixture(tmp_path, monkeypatch)
    (export_dir / "manifest.json").write_text(json.dumps({
        "export_version": "t23-text-export-1", "status": "QUANTIZED_PENDING_REGRESSION",
        "model": {"repo": "Qwen/Qwen3.5-0.8B"}, "quantized": {"q4_k_m": {
            "sha256": config.model_sha256}}, "converter": {
            "server_sha256": config.server_sha256,
            "llama_cpp_revision": config.llama_cpp_revision}}))
    config.model = export_dir / "q4_k_m.gguf"
    config.model.write_bytes(b"SIMULATED")
    with pytest.raises(ValueError, match="adapter_to_merged quality approval chain"):
        preflight(config, export_dir=export_dir, budget_path=budget,
                  selection_path=selection)


def test_t23_replay_counts_each_case_phase_and_concurrency(tmp_path, monkeypatch):
    from recipe_distillation.t23_cpu import _verify_planned_cells

    config, *_ = _fixture(tmp_path, monkeypatch)
    case = json.loads(config.workload.read_text())
    second = {**case, "id": "long", "input_bucket": "long", "prompt": "自编长输入"}
    config.workload.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n"
                                       for item in (case, second)))
    raw, warmups = [], []
    for item in (case, second):
        for concurrency in (1, 2, 4):
            for phase in ("cold", "warm"):
                count = config.trials_per_cell * (concurrency if phase == "cold" else 1)
                raw.extend({"case_id": item["id"], "input_bucket": item["input_bucket"],
                    "output_bucket": item["output_bucket"], "phase": phase,
                    "concurrency": concurrency, "threads": 2, "context_tokens": 512,
                    "max_output_tokens": 16, "request": {"prompt": item["prompt"]},
                    "attempt_id": f"{item['id']}-{phase}-{concurrency}-{number}"}
                    for number in range(count))
            warmups.append({"warmup_id": f"{item['id']}-2-{concurrency}-0"})
    _verify_planned_cells(config, raw, warmups)
    for row in raw:
        if row["case_id"] == "long":
            row["case_id"] = case["id"]
            row["input_bucket"] = case["input_bucket"]
            row["request"]["prompt"] = case["prompt"]
    with pytest.raises(ValueError, match="omit or duplicate planned case cells"):
        _verify_planned_cells(config, raw, warmups)
