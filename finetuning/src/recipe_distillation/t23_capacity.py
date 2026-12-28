"""Read only paired 0.6B/0.8B CPU and cost evidence; never select a winner."""

from __future__ import annotations

import json
from pathlib import Path

from .cost_ledger import project_scenarios, reconcile, reconcile_training
from .pilot_evidence import verify_real_pilot_artifacts
from .t18_benchmark import (
    BenchmarkConfig,
    _file_sha,
    _read,
    _workload,
    verify_target_report,
)
from .t23_cpu import _verify_planned_cells, verify_report
from .t23_matrix import compare_four_arm_matrices

VERSION = "t23-capacity-cost-pair-1"
HARDWARE = ("cpu_model", "physical_cores", "logical_cores", "isa_flags",
            "architecture", "os", "kernel", "physical_ram_bytes",
            "cpu_affinity_count", "cgroup_memory_limit_bytes")


def _rows(directory: Path, name: str) -> list[dict]:
    return [json.loads(line) for line in (directory / name).read_text(
        encoding="utf-8").splitlines()]


def _groups(report: dict) -> dict:
    result = {}
    for group in report["summary"]["groups"]:
        key = tuple(sorted(group["key"].items()))
        if key in result:
            raise ValueError("duplicate CPU group in verified report")
        result[key] = group
    return result


def _comparison_approval(config_path: Path, export: dict, route: str,
                         strict_pilot: Path, comparison_pilot: Path) -> dict:
    """Recompute the four-route matrix and its single frozen trial approval."""
    paths = _read(config_path)
    required = ("strict_spec", "comparison_spec", "matrix_report", "index_dir",
                "approval_path", "pilot_paths")
    if any(key not in paths for key in required):
        raise ValueError("T23 comparison approval paths are incomplete")
    try:
        pilots = {model: {name: Path(path) for name, path in routes.items()}
                  for model, routes in paths["pilot_paths"].items()}
        selected = {"strict_0_6b": strict_pilot, "comparison_0_8b": comparison_pilot}
        if any(pilots[model][route].resolve() != path.resolve()
               for model, path in selected.items()):
            raise ValueError("T23 selected route pilot differs from four-trial approval")
        report_path = Path(paths["matrix_report"])
        refreshed = compare_four_arm_matrices(_read(Path(paths["strict_spec"])),
            _read(Path(paths["comparison_spec"])), Path(paths["index_dir"]),
            approval_path=Path(paths["approval_path"]), pilot_paths=pilots)
        saved = _read(report_path)
    except (AttributeError, KeyError, TypeError) as error:
        raise ValueError("T23 four-route comparison approval is malformed") from error
    if (refreshed != saved or saved.get("stage") != "final" or
            saved.get("status") != "REVIEW_REQUIRED" or saved.get("blockers") or
            saved.get("dataset_sha256") != export.get("gold_manifest_sha256") or
            not isinstance(saved.get("trial_evidence"), dict) or
            saved["trial_evidence"].get("approval_sha256") != _file_sha(
                Path(paths["approval_path"])) or
            export.get("matrix", {}).get("report_sha256") != _file_sha(report_path) or
            export["matrix"].get("strict_spec_sha256") != _file_sha(Path(paths[
                "strict_spec"])) or
            export["matrix"].get("comparison_spec_sha256") != _file_sha(Path(paths[
                "comparison_spec"])) or
            export["matrix"].get("approval_sha256") != _file_sha(Path(paths[
                "approval_path"]))):
        raise ValueError("T23 frozen four-route approval differs from selected export")
    return saved["trial_evidence"]


def compare(*, strict_run: Path, strict_export: Path, strict_model: Path,
            comparison_run: Path, comparison_export: Path,
            comparison_selection: Path, budget: Path,
            strict_pilot: Path, comparison_pilot: Path,
            database: Path, rate_card: Path, invoices: Path | None = None,
            reservation_state: Path | None = None,
            reviewed_pilot: Path | None = None,
            scenario_assumptions: Path | None = None,
            comparison_evidence: Path | None = None) -> dict:
    """Revalidate both upstream chains and show only observations with known provenance."""
    strict = verify_target_report(strict_run / "manifest.json", budget, strict_model)
    comparison_receipt = verify_report(comparison_run, export_dir=comparison_export,
                                       budget_path=budget,
                                       selection_path=comparison_selection)
    comparison = _read(comparison_run / "manifest.json")
    if comparison_receipt["status"] != "REVIEW_REQUIRED_TARGET_MEASURED":
        raise ValueError("0.8B CPU report did not meet its frozen target")
    strict_config = BenchmarkConfig.model_validate(strict["config"])
    comparison_config = BenchmarkConfig.model_validate(comparison["config"])
    strict_export_manifest = _read(strict_export / "manifest.json")
    comparison_export_manifest = _read(comparison_export / "manifest.json")
    if (strict_config.t17_export_dir is None or
            strict_config.t17_export_dir.resolve() != strict_export.resolve() or
            strict_export_manifest.get("model", {}).get("repo") != "Qwen/Qwen3-0.6B" or
            comparison_export_manifest.get("model", {}).get("repo") !=
            "Qwen/Qwen3.5-0.8B" or
            strict_export_manifest.get("gold_manifest_sha256") !=
            comparison_export_manifest.get("gold_manifest_sha256") or
            strict_export_manifest.get("route") != comparison_export_manifest.get("route") or
            _file_sha(budget) != comparison_receipt["budget_sha256"]):
        raise ValueError("CPU models differ in Gold, route, budget or export identity")
    route = strict_export_manifest["route"]
    if route not in {"direct", "layered"}:
        raise ValueError("CPU comparison lacks a selected route")
    if comparison_evidence is None:
        raise ValueError("T23 frozen comparison approval is absent")
    trial_evidence = _comparison_approval(comparison_evidence,
        comparison_export_manifest, route, strict_pilot, comparison_pilot)
    receipts = trial_evidence["trial_receipts"]
    if (set(receipts) != {"strict_0_6b", "comparison_0_8b"} or
            any(set(receipts[model]) != {"direct", "layered"} for model in receipts)):
        raise ValueError("T23 comparison approval lacks four model/route receipts")
    strict_pilot_evidence = verify_real_pilot_artifacts(
        strict_pilot, route=route, model="Qwen/Qwen3-0.6B")
    comparison_pilot_evidence = verify_real_pilot_artifacts(
        comparison_pilot, route=route, model="Qwen/Qwen3.5-0.8B")
    if (strict_export_manifest.get("adapter", {}).get("pilot_manifest_sha256") !=
            _file_sha(strict_pilot) or
            comparison_export_manifest.get("adapter", {}).get("pilot_manifest_sha256") !=
            _file_sha(comparison_pilot) or
            receipts["strict_0_6b"][route]["pilot_manifest_sha256"] !=
            _file_sha(strict_pilot) or
            receipts["comparison_0_8b"][route]["pilot_manifest_sha256"] !=
            _file_sha(comparison_pilot) or
            receipts["strict_0_6b"][route]["adapter_model_sha256"] !=
            strict_pilot_evidence["adapter_model_sha256"] or
            receipts["comparison_0_8b"][route]["adapter_model_sha256"] !=
            comparison_pilot_evidence["adapter_model_sha256"] or
            receipts["strict_0_6b"][route]["adapter_config_sha256"] !=
            strict_pilot_evidence["adapter_config_sha256"] or
            receipts["comparison_0_8b"][route]["adapter_config_sha256"] !=
            comparison_pilot_evidence["adapter_config_sha256"] or
            strict_export_manifest.get("adapter", {}).get("files", {}).get(
                "adapter_model.safetensors", {}).get("sha256") !=
            strict_pilot_evidence["adapter_model_sha256"] or
            comparison_export_manifest.get("adapter", {}).get("files", {}).get(
                "adapter_model.safetensors", {}).get("sha256") !=
            comparison_pilot_evidence["adapter_model_sha256"]):
        raise ValueError("CPU export does not bind selected real route adapters")
    strict_workload = _workload(strict_config.workload, require_output_upper=True)[1]
    comparison_workload = _workload(comparison_config.workload, require_output_upper=True)[1]
    if (strict_workload != comparison_workload or
            strict_workload != strict["workload_sha256"] or
            strict_workload != comparison["workload_sha256"] or
            strict_config.profiles != comparison_config.profiles or
            strict_config.trials_per_cell != comparison_config.trials_per_cell or
            strict_config.concurrencies != comparison_config.concurrencies or
            strict_config.phases != comparison_config.phases or
            strict_config.request_timeout_seconds != comparison_config.request_timeout_seconds or
            strict_config.server_sha256 != comparison_config.server_sha256 or
            strict_config.llama_cpp_revision != comparison_config.llama_cpp_revision or
            any(strict.get("hardware", {}).get(key) != comparison.get("hardware", {}).get(key)
                for key in HARDWARE)):
        raise ValueError("CPU runs differ in workload, hardware, server binary or settings")
    # The strict T18 verifier checks total attempts; repeat the T23 per-cell audit
    # on its raw rows so equal totals cannot hide a different workload distribution.
    _verify_planned_cells(strict_config, _rows(strict_run, "raw.jsonl"),
                          _rows(strict_run, "warmup.jsonl"))
    left, right = _groups(strict), _groups(comparison)
    if set(left) != set(right):
        raise ValueError("CPU reports cover different length/profile cells")
    paired = []
    for key in sorted(left):
        first, second = left[key], right[key]
        if first["attempts"] != second["attempts"] or first["coverage"] != "COMPLETE" or second[
                "coverage"] != "COMPLETE":
            raise ValueError("CPU pair has unequal or incomplete cell samples")
        paired.append({"key": first["key"], "attempts_per_model": first["attempts"],
            "strict_0_6b": {name: first[name] for name in (
                "total_latency_ms_all_terminals", "ttft_ms", "peak_rss_bytes",
                "prompt_tokens_per_second", "decode_tokens_per_second", "client_queue_ms",
                "server_queue_ms", "counts")},
            "comparison_0_8b": {name: second[name] for name in (
                "total_latency_ms_all_terminals", "ttft_ms", "peak_rss_bytes",
                "prompt_tokens_per_second", "decode_tokens_per_second", "client_queue_ms",
                "server_queue_ms", "counts")}})
    costs = {"strict_0_6b": reconcile_training(strict_pilot,
        strict_pilot.parent / "pilot-budget-state.json"),
        "comparison_0_8b": reconcile_training(comparison_pilot,
        comparison_pilot.parent / "pilot-budget-state.json")}
    api = reconcile(database, rate_card, invoices, reservation_state)
    scenarios = None
    if (reviewed_pilot is None) != (scenario_assumptions is None):
        raise ValueError("reviewed yield and scenario assumptions must be paired")
    if reviewed_pilot is not None:
        scenarios = project_scenarios(api, _read(reviewed_pilot), _read(scenario_assumptions))
    return {"version": VERSION, "status": "REVIEW_REQUIRED_NO_WINNER", "winner": None,
        "route": route, "gold_manifest_sha256": strict_export_manifest[
            "gold_manifest_sha256"], "workload_sha256": strict_workload,
        "target_budget_sha256": _file_sha(budget), "target_hardware": {
            key: strict["hardware"].get(key) for key in HARDWARE},
        "evidence_sha256": {"strict_cpu": _file_sha(strict_run / "manifest.json"),
            "comparison_cpu": _file_sha(comparison_run / "manifest.json"),
            "comparison_target": _file_sha(comparison_run / "t23-target.json"),
            "strict_export": _file_sha(strict_export / "manifest.json"),
            "comparison_export": _file_sha(comparison_export / "manifest.json"),
            "strict_pilot": _file_sha(strict_pilot),
            "comparison_pilot": _file_sha(comparison_pilot),
            "comparison_approval": trial_evidence["approval_sha256"],
            "comparison_matrix": comparison_export_manifest["matrix"]["report_sha256"]},
        "cpu_cells": paired,
        "cost": {"training_by_model": costs,
            "shared_api": {"status": api["status"],
                           "input_sha256": api["input_sha256"],
                           "summary": api["summary"]},
            "deployment_cash_usd": None,
            "cash_per_automatic_success_usd": None,
            "cost_boundary": "training rental is an estimate; shared API cash is not allocated by model; deployment cash and effective-request denominator are unobserved",
            "scale_scenarios": scenarios},
        "comparison_note": "same cases/settings; CPU runs are independent waves, so no paired latency confidence interval or automatic winner"}
