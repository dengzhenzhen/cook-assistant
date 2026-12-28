"""Independent T23 CPU gate probes with explicitly self-authored evidence."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from recipe_distillation import t23_cpu
from recipe_distillation.t18_benchmark import BENCHMARK_VERSION
from recipe_distillation.t18_measure import MEASUREMENT_VERSION, summarize_records
from recipe_distillation.t23_cpu import _verify_planned_cells


def _dev_fixture():
    path = Path(__file__).resolve().parents[1] / "test_t23_cpu.py"
    spec = importlib.util.spec_from_file_location("qa_t23_cpu_fixture", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._fixture


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _self_authored_target(tmp_path, monkeypatch, *, with_prequant=True):
    config, export_dir, budget, selection = _dev_fixture()(tmp_path, monkeypatch)
    conversions = {}
    conversion_proofs = {}
    if with_prequant:
        for pair in ("adapter_to_merged", "merged_to_f16"):
            report_path = tmp_path / f"{pair}.json"
            approval_path = tmp_path / f"{pair}-approval.json"
            report_path.write_text(json.dumps({"SIMULATED": pair}))
            approval_path.write_text(json.dumps({"SIMULATED": pair}))
            report_sha, approval_sha = _sha(report_path), _sha(approval_path)
            conversions[pair] = {"report_path": str(report_path),
                                 "report_sha256": report_sha,
                                 "approval_path": str(approval_path),
                                 "approval_sha256": approval_sha}
            conversion_proofs[pair + "_approval"] = {"report_sha256": report_sha,
                                                       "approval_sha256": approval_sha}
        monkeypatch.setattr(t23_cpu, "_approval", lambda _approval_path, _report_path,
                            pair, _export, _directory: conversion_proofs[pair + "_approval"])
    export = {"export_version": t23_cpu.EXPORT_VERSION,
              "status": "QUANTIZED_PENDING_REGRESSION",
              "model": {"repo": "Qwen/Qwen3.5-0.8B"}, "route": "direct",
              "candidate": "finetuned", "quantized": {"q4_k_m": {
                  "sha256": config.model_sha256}}, "converter": {
                  "server_sha256": config.server_sha256,
                  "llama_cpp_revision": config.llama_cpp_revision},
              **conversion_proofs}
    (export_dir / "manifest.json").write_text(json.dumps(export))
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
        reports[pair] = {"path": str(path), "sha256": _sha(path)}
    monkeypatch.setattr(t23_cpu, "compare_stages", lambda **kwargs: json.loads(
        (tmp_path / f"{kwargs['stage_pair']}.json").read_text()))
    last = tmp_path / "q5_k_m_to_q4_k_m.json"
    selection.write_text(json.dumps({"selection_version": t23_cpu.VERSION,
        "status": "approved_after_t23_review", "quantization": "q4_k_m",
        "model_sha256": config.model_sha256,
        "export_manifest_sha256": _sha(export_dir / "manifest.json"),
        "quality_report_sha256": _sha(last), "budget_sha256": _sha(budget),
        "reviewer_id": "SIMULATED", "approved_at": "2026-12-02T00:00:00Z",
        "conversion_reviews": conversions, "stage_reports": reports}))
    return config, export_dir, budget, selection


def test_target_rejects_quantized_export_without_prequant_quality_approvals(tmp_path,
                                                                             monkeypatch):
    config, export_dir, budget, selection = _self_authored_target(
        tmp_path, monkeypatch, with_prequant=False)
    export = json.loads((export_dir / "manifest.json").read_text())
    assert "adapter_to_merged_approval" not in export
    assert "merged_to_f16_approval" not in export
    with pytest.raises(ValueError, match="adapter_to_merged quality approval chain"):
        t23_cpu.preflight(config, export_dir=export_dir, budget_path=budget,
                          selection_path=selection)


def test_target_rejects_changed_final_quant_report_even_with_old_selection(tmp_path,
                                                                             monkeypatch):
    config, export_dir, budget, selection = _self_authored_target(tmp_path, monkeypatch)
    proof = t23_cpu.preflight(config, export_dir=export_dir, budget_path=budget,
                              selection_path=selection)
    assert proof["target_gate"]["final_quality_report_sha256"]
    final = tmp_path / "q5_k_m_to_q4_k_m.json"
    final.write_text(final.read_text() + " ")
    with pytest.raises(ValueError, match="stale or unaudited"):
        t23_cpu.preflight(config, export_dir=export_dir, budget_path=budget,
                          selection_path=selection)


def test_target_rejects_changed_conversion_review_even_if_quant_reports_unchanged(
        tmp_path, monkeypatch):
    config, export_dir, budget, selection = _self_authored_target(tmp_path, monkeypatch)
    assert t23_cpu.preflight(config, export_dir=export_dir, budget_path=budget,
                             selection_path=selection)["target_gate"]["conversion_reviews"]
    report = tmp_path / "adapter_to_merged.json"
    report.write_text(report.read_text() + " ")
    with pytest.raises(ValueError, match="conversion report or approval bytes changed"):
        t23_cpu.preflight(config, export_dir=export_dir, budget_path=budget,
                          selection_path=selection)


def test_rag_candidate_requires_separate_same_workload_retrieval_report(tmp_path,
                                                                          monkeypatch):
    config, export_dir, budget, selection = _self_authored_target(tmp_path, monkeypatch)
    export_path = export_dir / "manifest.json"
    export = json.loads(export_path.read_text())
    export["candidate"] = "finetuned_rag"
    export_path.write_text(json.dumps(export))
    chosen = json.loads(selection.read_text())
    chosen["export_manifest_sha256"] = _sha(export_path)
    selection.write_text(json.dumps(chosen))
    with pytest.raises(ValueError, match="separate retrieval overhead"):
        t23_cpu.preflight(config, export_dir=export_dir, budget_path=budget,
                          selection_path=selection)


def test_replay_rejects_rehashed_rows_missing_entire_planned_bucket(tmp_path, monkeypatch):
    config, export_dir, budget, selection = _self_authored_target(tmp_path, monkeypatch)
    long = {"id": "long-case", "input_bucket": "long", "output_bucket": "long",
            "prompt": "自编长病例", "minimum_input_tokens": 1,
            "maximum_input_tokens": 100, "minimum_output_tokens": 1,
            "maximum_output_tokens": 16}
    with config.workload.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(long, ensure_ascii=False) + "\n")
    targets = {"threads": 2, "concurrency": 1, "context_tokens": 512,
               "output_tokens": 16, "target_cpu_p95_latency_ms": 100,
               "target_cpu_p50_latency_ms": 100, "first_token_p95_latency_ms": 100,
               "cold_start_ms": 100, "peak_rss_bytes": 1000}
    hardware = {"cpu_model": "Toy CPU"}
    gate = {"targets": targets, "budget_sha256": _sha(budget),
            "export_manifest_sha256": _sha(export_dir / "manifest.json"),
            "selection_sha256": _sha(selection), "stage_reports": {},
            "conversion_reviews": {},
            "final_quality_report_sha256": "a" * 64, "rag_overhead": None}
    proof = {"hardware": hardware, "workload_sha256": _sha(config.workload),
             "workload_count": 2, "target_gate": gate}
    monkeypatch.setattr(t23_cpu, "preflight", lambda *_args, **_kwargs: proof)
    rows = []
    for phase in ("cold", "warm"):
        for number in range(300):
            started = number * 10 + (0 if phase == "cold" else 10000)
            rows.append({"measurement_version": MEASUREMENT_VERSION,
                "attempt_id": f"{phase}-{number}", "case_id": "fixture",
                "phase": phase, "input_bucket": "short", "output_bucket": "short",
                "concurrency": 1, "threads": 2, "context_tokens": 512,
                "max_output_tokens": 16, "status": "success", "total_ms": 1,
                "ttft_ms": 0.5, "peak_rss_bytes": 100,
                "cold_start_ms": 1 if phase == "cold" else None,
                "server_instance_id": f"cold-{number}" if phase == "cold" else "warm",
                "wave_id": f"{phase}-{number}", "wave_expected_concurrency": 1,
                "started_monotonic_ns": started, "ended_monotonic_ns": started + 1,
                "length_bucket_match": True, "request": {"prompt": "自编"}})
    summary = summarize_records(rows)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    raw = run_dir / "raw.jsonl"
    raw.write_text("".join(json.dumps(row) + "\n" for row in rows))
    warmups = run_dir / "warmup.jsonl"
    warmups.write_text("".join(json.dumps({"status": "success"}) + "\n"
                               for _ in range(6)))
    report = {"benchmark_version": BENCHMARK_VERSION,
              "measurement_version": MEASUREMENT_VERSION,
              "status": "ENGINEERING_ONLY_NO_TARGET_ACCEPTANCE",
              "scope": "engineering_only", "config": config.model_dump(mode="json"),
              "model_sha256": config.model_sha256,
              "workload_sha256": proof["workload_sha256"],
              "server_sha256": config.server_sha256,
              "hardware": hardware, "workload_count": 2, "projected_attempts": 600,
              "summary": summary,
              "measurement_code_sha256": {"measure": _sha(Path(t23_cpu.__file__).with_name(
                  "t18_measure.py")), "benchmark": _sha(Path(t23_cpu.__file__).with_name(
                  "t18_benchmark.py"))},
              "files": {"raw.jsonl": {"sha256": _sha(raw), "count": len(rows)},
                        "warmup.jsonl": {"sha256": _sha(warmups), "count": 6}}}
    manifest = run_dir / "manifest.json"
    manifest.write_text(json.dumps(report))
    saved = {"t23_cpu_version": t23_cpu.VERSION,
             "status": "REVIEW_REQUIRED_TARGET_MEASURED",
             "t18_manifest_sha256": _sha(manifest),
             "model_sha256": config.model_sha256,
             "budget_sha256": gate["budget_sha256"],
             "export_manifest_sha256": gate["export_manifest_sha256"],
             "selection_sha256": gate["selection_sha256"],
             "stage_reports": {}, "conversion_reviews": {},
             "manual_decision_required": True}
    (run_dir / "t23-target.json").write_text(json.dumps(saved))
    assert {row["input_bucket"] for row in rows} == {"short"}
    with pytest.raises(ValueError, match="omit or duplicate planned case cells"):
        t23_cpu.verify_report(run_dir, export_dir=export_dir, budget_path=budget,
                              selection_path=selection)


def test_planned_cells_bind_prompt_and_warmup_identity(tmp_path, monkeypatch):
    config, *_ = _self_authored_target(tmp_path, monkeypatch)
    case = json.loads(config.workload.read_text())
    raw = []
    warmups = []
    for concurrency in (1, 2, 4):
        for phase in ("cold", "warm"):
            count = config.trials_per_cell * (concurrency if phase == "cold" else 1)
            raw.extend({"case_id": case["id"], "input_bucket": case["input_bucket"],
                        "output_bucket": case["output_bucket"], "phase": phase,
                        "concurrency": concurrency, "threads": 2,
                        "context_tokens": 512, "max_output_tokens": 16,
                        "request": {"prompt": case["prompt"]},
                        "attempt_id": f"{phase}-{concurrency}-{index}"}
                       for index in range(count))
        warmups.append({"warmup_id": f"{case['id']}-2-{concurrency}-0"})
    _verify_planned_cells(config, raw, warmups)
    raw[0]["request"]["prompt"] = "other prompt"
    with pytest.raises(ValueError, match="planned case, bucket or profile"):
        _verify_planned_cells(config, raw, warmups)
    raw[0]["request"]["prompt"] = case["prompt"]
    warmups[0]["warmup_id"] = "other-case-2-1-0"
    with pytest.raises(ValueError, match="warmup rows differ"):
        _verify_planned_cells(config, raw, warmups)
