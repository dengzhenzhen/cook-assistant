"""Target CPU evidence for a reviewed Qwen3.5 export, using T18 measurements."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .pilot_training import _validate_t01_targets
from .t17_export import _review_time
from .t18_benchmark import (
    BENCHMARK_VERSION,
    BenchmarkConfig,
    _file_sha,
    _read,
    _workload,
    meets_target_budget,
)
from .t18_benchmark import (
    preflight as t18_preflight,
)
from .t18_benchmark import (
    run as t18_run,
)
from .t18_measure import MEASUREMENT_VERSION, summarize_records
from .t23_export import EXPORT_VERSION, _approval
from .t23_regression import compare_stages

VERSION = "t23-target-cpu-1"


def _chain(stage: str) -> list[str]:
    return ["f16_to_q8_0", "q8_0_to_q5_k_m", "q5_k_m_to_q4_k_m"][:{
        "q8_0": 1, "q5_k_m": 2, "q4_k_m": 3}[stage]]


def _verify_planned_cells(config: BenchmarkConfig, raw: list[dict],
                          warmups: list[dict]) -> None:
    """Recount every immutable workload × profile × phase × concurrency cell."""
    workload, _ = _workload(config.workload, require_output_upper=True)
    cases = {case["id"]: case for case in workload}
    expected = Counter()
    warmup_ids = Counter()
    for profile in config.profiles:
        profile_key = (profile.threads, profile.context_tokens, profile.max_output_tokens)
        for concurrency in config.concurrencies:
            for case in workload:
                for phase in config.phases:
                    expected[(case["id"], *profile_key, phase, concurrency)] = (
                        config.trials_per_cell * concurrency if phase == "cold" else
                        config.trials_per_cell)
                warmup_ids.update(f"{case['id']}-{profile.threads}-{concurrency}-{index}"
                                  for index in range(config.warmup_requests))
    actual = Counter()
    attempt_ids = set()
    for row in raw:
        case = cases.get(row.get("case_id"))
        key = (row.get("case_id"), row.get("threads"), row.get("context_tokens"),
               row.get("max_output_tokens"), row.get("phase"), row.get("concurrency"))
        attempt_id = row.get("attempt_id")
        if (case is None or key not in expected or
                row.get("input_bucket") != case["input_bucket"] or
                row.get("output_bucket") != case["output_bucket"] or
                not isinstance(attempt_id, str) or not attempt_id or
                attempt_id in attempt_ids or
                not isinstance(row.get("request"), dict) or
                row["request"].get("prompt") != case["prompt"]):
            raise ValueError("T23 raw row differs from planned case, bucket or profile")
        attempt_ids.add(attempt_id)
        actual[key] += 1
    if actual != expected:
        raise ValueError("T23 raw measurements omit or duplicate planned case cells")
    seen_warmups = [row.get("warmup_id") for row in warmups]
    if Counter(seen_warmups) != warmup_ids:
        raise ValueError("T23 warmup rows differ from planned case cells")


def preflight(config: BenchmarkConfig, *, export_dir: Path, budget_path: Path,
              selection_path: Path) -> dict:
    """Reject missing candidate, target host, or quality chain before server startup."""
    if config.scope != "engineering_only" or config.trials_per_cell < 30:
        raise ValueError("T23 requires T18 measurement mode and 30 trials per cell")
    measured = t18_preflight(config)
    budget = _read(budget_path)
    if (budget.get("status") != "frozen_before_first_training" or
            not isinstance(budget.get("reviewer_id"), str) or
            not budget["reviewer_id"].strip() or
            not _review_time(budget.get("frozen_at"))):
        raise ValueError("T23 target budget was not frozen before training")
    targets = _validate_t01_targets(budget)
    hardware = measured["hardware"]
    workload, _ = _workload(config.workload, require_output_upper=True)
    if (targets["target_cpu_model"] != hardware["cpu_model"] or
            targets["target_cpu_cores"] != hardware["physical_cores"] or
            targets["target_cpu_isa"] not in hardware["isa_flags"] + [hardware["architecture"]] or
            targets["target_os"] != hardware["os"] or
            targets["target_physical_ram_bytes"] != hardware["physical_ram_bytes"] or
            hardware["available_ram_bytes_at_start"] < targets["target_available_ram_bytes"] or
            (hardware.get("cpu_affinity_count") is not None and
             hardware["cpu_affinity_count"] < targets["target_cpu_cores"]) or
            (hardware.get("cgroup_memory_limit_bytes") is not None and
             hardware["cgroup_memory_limit_bytes"] < targets["target_available_ram_bytes"]) or
            targets["llama_cpp_revision"] != config.llama_cpp_revision or
            targets["threads"] not in {profile.threads for profile in config.profiles} or
            targets["concurrency"] not in config.concurrencies or
            config.request_timeout_seconds * 1000 > targets["timeout_ms"] or
            max(row["maximum_input_tokens"] for row in workload) > targets["input_tokens"] or
            not any(profile.context_tokens == targets["context_tokens"] and
                    profile.max_output_tokens == targets["output_tokens"]
                    for profile in config.profiles)):
        raise ValueError("T23 host, workload or profile differs from frozen T01 target")
    export = _read(export_dir / "manifest.json")
    stage = targets["quantization"]
    if (stage not in {"q8_0", "q5_k_m", "q4_k_m"} or
            export.get("export_version") != EXPORT_VERSION or
            export.get("status") != "QUANTIZED_PENDING_REGRESSION" or
            export.get("model", {}).get("repo") != "Qwen/Qwen3.5-0.8B" or
            export.get("quantized", {}).get(stage, {}).get("sha256") != config.model_sha256 or
            config.model.resolve() != (export_dir / f"{stage}.gguf").resolve() or
            export.get("converter", {}).get("server_sha256") != config.server_sha256 or
            export.get("converter", {}).get("llama_cpp_revision") !=
            config.llama_cpp_revision):
        raise ValueError("T23 target model is not the reviewed 0.8B export")
    selection = _read(selection_path)
    conversion = selection.get("conversion_reviews")
    conversion_pairs = ("adapter_to_merged", "merged_to_f16")
    if not isinstance(conversion, dict) or set(conversion) != set(conversion_pairs):
        raise ValueError("T23 selected candidate lacks adapter_to_merged quality approval chain")
    conversion_hashes = {}
    for pair in conversion_pairs:
        entry = conversion[pair]
        if (not isinstance(entry, dict) or set(entry) != {
                "report_path", "report_sha256", "approval_path", "approval_sha256"} or
                any(not isinstance(entry[key], str) or not entry[key] for key in (
                    "report_path", "approval_path"))):
            raise ValueError("T23 conversion review reference is incomplete")
        report_path = Path(entry["report_path"])
        approval_path = Path(entry["approval_path"])
        if (_file_sha(report_path) != entry["report_sha256"] or
                _file_sha(approval_path) != entry["approval_sha256"]):
            raise ValueError("T23 conversion report or approval bytes changed")
        checked = _approval(approval_path, report_path, pair, export, export_dir)
        if (checked != export.get(pair + "_approval") or
                checked != {"report_sha256": entry["report_sha256"],
                            "approval_sha256": entry["approval_sha256"]}):
            raise ValueError("T23 conversion approval differs from export manifest")
        conversion_hashes[pair] = checked
    pairs = _chain(stage)
    stage_reports = selection.get("stage_reports")
    if not isinstance(stage_reports, dict) or set(stage_reports) != set(pairs):
        raise ValueError("T23 selected quantization lacks complete stage reports")
    hashes = {}
    for pair in pairs:
        entry = stage_reports[pair]
        if (not isinstance(entry, dict) or set(entry) != {"path", "sha256"} or
                not isinstance(entry["path"], str) or not entry["path"]):
            raise ValueError("T23 stage report reference is incomplete")
        path = Path(entry["path"])
        report = _read(path)
        sources = report.get("evidence_paths")
        if not isinstance(sources, dict):
            raise ValueError("T23 stage report lacks snapshots")
        replayed = compare_stages(stage_pair=pair, left_dir=Path(sources["left_dir"]),
            right_dir=Path(sources["right_dir"]),
            left_reviews=Path(sources["left_reviews"]) if sources["left_reviews"] else None,
            right_reviews=Path(sources["right_reviews"]) if sources["right_reviews"] else None,
            gold_dir=Path(sources["gold_dir"]), export_dir=Path(sources["export_dir"]))
        if (replayed != report or report.get("status") != "REVIEW_REQUIRED" or
                report.get("issues") or report.get("case_count", 0) < 300 or
                Path(sources["export_dir"]).resolve() != export_dir.resolve() or
                report.get("route") != export.get("route") or
                _file_sha(path) != entry["sha256"]):
            raise ValueError("T23 stage report is stale or unaudited")
        hashes[pair] = entry["sha256"]
    last_path = Path(stage_reports[pairs[-1]]["path"])
    if (report.get("artifacts", {}).get(stage) != config.model_sha256 or
            selection.get("selection_version") != VERSION or
            selection.get("status") != "approved_after_t23_review" or
            selection.get("quantization") != stage or
            selection.get("model_sha256") != config.model_sha256 or
            selection.get("export_manifest_sha256") != _file_sha(export_dir / "manifest.json") or
            selection.get("quality_report_sha256") != _file_sha(last_path) or
            selection.get("budget_sha256") != _file_sha(budget_path) or
            not isinstance(selection.get("reviewer_id"), str) or
            not selection["reviewer_id"].strip() or
            not _review_time(selection.get("approved_at"))):
        raise ValueError("T23 target quantization lacks bound human selection")
    rag_evidence = None
    if export.get("candidate") == "finetuned_rag":
        from .t18_rag import RAG_VERSION

        if config.rag_report is None:
            raise ValueError("T23 RAG target needs a separate retrieval overhead report")
        rag = _read(config.rag_report / "manifest.json")
        raw_path = config.rag_report / "raw.jsonl"
        if (rag.get("rag_version") != RAG_VERSION or
                rag.get("status") != "RAG_OVERHEAD_MEASURED" or
                rag.get("summary", {}).get("status") != "MEASURED" or
                rag.get("workload_sha256") != _file_sha(config.workload) or
                rag.get("index_documents_sha256") != export.get(
                    "selected_inference_binding", {}).get("index_sha256") or
                any(rag.get("hardware", {}).get(key) != hardware.get(key) for key in (
                    "cpu_model", "physical_cores", "logical_cores", "isa_flags",
                    "architecture", "os", "kernel", "physical_ram_bytes",
                    "cpu_affinity_count", "cgroup_memory_limit_bytes")) or
                rag.get("files", {}).get("raw.jsonl", {}).get("sha256") !=
                _file_sha(raw_path)):
            raise ValueError("T23 RAG overhead is missing or mismatched")
        rag_evidence = {"rag_report_sha256": _file_sha(config.rag_report / "manifest.json"),
                        "index_documents_sha256": rag["index_documents_sha256"]}
    return {**measured, "target_gate": {"targets": targets,
        "budget_sha256": _file_sha(budget_path),
        "export_manifest_sha256": _file_sha(export_dir / "manifest.json"),
        "selection_sha256": _file_sha(selection_path), "stage_reports": hashes,
        "conversion_reviews": conversion_hashes,
        "final_quality_report_sha256": _file_sha(last_path),
        "rag_overhead": rag_evidence}, "t23_cpu_version": VERSION}


def run(config: BenchmarkConfig, *, export_dir: Path, budget_path: Path,
        selection_path: Path, output_root: Path, version: str) -> dict:
    """Run T18's raw CPU matrix; publish a separate bound 0.8B target decision."""
    proof = preflight(config, export_dir=export_dir, budget_path=budget_path,
                      selection_path=selection_path)
    result = t18_run(config, output_root, version)
    current = preflight(config, export_dir=export_dir, budget_path=budget_path,
                        selection_path=selection_path)
    if (current["target_gate"] != proof["target_gate"] or
            current["workload_sha256"] != proof["workload_sha256"] or
            result["benchmark_version"] != BENCHMARK_VERSION):
        raise ValueError("T23 target evidence changed during CPU measurement")
    directory = output_root / version
    raw = [json.loads(line) for line in (directory / "raw.jsonl").read_text(
        encoding="utf-8").splitlines()]
    warmups = [json.loads(line) for line in (directory / "warmup.jsonl").read_text(
        encoding="utf-8").splitlines()]
    _verify_planned_cells(config, raw, warmups)
    summary = summarize_records(raw)
    passed = (summary == result["summary"] and meets_target_budget(config,
              proof["target_gate"]["targets"], summary, raw, warmups))
    receipt = {"t23_cpu_version": VERSION, "status": "REVIEW_REQUIRED_TARGET_MEASURED"
               if passed else "TARGET_BUDGET_FAILED", "t18_manifest_sha256": _file_sha(
                   directory / "manifest.json"), "model_sha256": config.model_sha256,
               "budget_sha256": proof["target_gate"]["budget_sha256"],
               "export_manifest_sha256": proof["target_gate"]["export_manifest_sha256"],
               "selection_sha256": proof["target_gate"]["selection_sha256"],
               "stage_reports": proof["target_gate"]["stage_reports"],
               "conversion_reviews": proof["target_gate"]["conversion_reviews"],
               "manual_decision_required": True}
    (directory / "t23-target.json").write_text(json.dumps(receipt, sort_keys=True,
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt


def verify_report(directory: Path, *, export_dir: Path, budget_path: Path,
                  selection_path: Path) -> dict:
    """Replay hashes, raw summaries and current upstream eligibility before consumption."""
    saved = _read(directory / "t23-target.json")
    report = _read(directory / "manifest.json")
    config = BenchmarkConfig.model_validate(report.get("config"))
    proof = preflight(config, export_dir=export_dir, budget_path=budget_path,
                      selection_path=selection_path)
    code = {"measure": _file_sha(Path(__file__).with_name("t18_measure.py")),
            "benchmark": _file_sha(Path(__file__).with_name("t18_benchmark.py"))}
    if (report.get("benchmark_version") != BENCHMARK_VERSION or
            report.get("measurement_version") != MEASUREMENT_VERSION or
            report.get("measurement_code_sha256") != code or
            report.get("status") != "ENGINEERING_ONLY_NO_TARGET_ACCEPTANCE" or
            report.get("scope") != "engineering_only" or
            report.get("model_sha256") != config.model_sha256 or
            report.get("workload_sha256") != proof["workload_sha256"] or
            report.get("server_sha256") != config.server_sha256 or
            any(report.get("hardware", {}).get(key) != proof["hardware"].get(key) for key in (
                "cpu_model", "physical_cores", "logical_cores", "isa_flags",
                "architecture", "os", "kernel", "physical_ram_bytes",
                "cpu_affinity_count", "cgroup_memory_limit_bytes"))):
        raise ValueError("T23 underlying T18 measurement version or binding differs")
    def rows(name: str) -> list[dict]:
        receipt = report["files"][name]
        path = directory / name
        data = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        if _file_sha(path) != receipt["sha256"] or len(data) != receipt["count"]:
            raise ValueError("T23 raw measurement changed: " + name)
        return data

    raw, warmups = rows("raw.jsonl"), rows("warmup.jsonl")
    _verify_planned_cells(config, raw, warmups)
    summary = summarize_records(raw)
    expected = {"t23_cpu_version": VERSION, "status": "REVIEW_REQUIRED_TARGET_MEASURED"
                if summary == report["summary"] and meets_target_budget(
                    config, proof["target_gate"]["targets"], summary, raw, warmups)
                else "TARGET_BUDGET_FAILED",
                "t18_manifest_sha256": _file_sha(directory / "manifest.json"),
                "model_sha256": config.model_sha256,
                "budget_sha256": proof["target_gate"]["budget_sha256"],
                "export_manifest_sha256": proof["target_gate"]["export_manifest_sha256"],
                "selection_sha256": proof["target_gate"]["selection_sha256"],
                "stage_reports": proof["target_gate"]["stage_reports"],
                "conversion_reviews": proof["target_gate"]["conversion_reviews"],
                "manual_decision_required": True}
    if (saved != expected or len(raw) != report.get("projected_attempts") or
            len(warmups) != proof["workload_count"] * len(config.profiles) * 3 *
            config.warmup_requests or
            summary != report.get("summary")):
        raise ValueError("T23 target report differs from raw measurements or current proof")
    return saved
