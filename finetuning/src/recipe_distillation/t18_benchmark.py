"""Guarded CPU-only llama-server benchmark on a frozen workload."""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import socket
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from .pilot_training import _validate_t01_targets
from .t17_export import EXPORT_VERSION, _review_time
from .t17_regression import compare_stages
from .t18_measure import MEASUREMENT_VERSION, measure_completion, summarize_records

BENCHMARK_VERSION = "t18-cpu-1.1"
HEX_SHA = re.compile(r"[0-9a-f]{64}")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path) -> str:
    if not path.is_file():
        raise ValueError("T18 pinned file is missing: " + str(path))
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("T18 JSON record must be an object")
    return value


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    threads: int = Field(strict=True, ge=1, le=64)
    context_tokens: int = Field(strict=True, ge=256, le=32768)
    max_output_tokens: int = Field(strict=True, ge=1, le=8192)


class BenchmarkConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    benchmark_version: str = BENCHMARK_VERSION
    scope: str = "engineering_only"
    server: Path
    server_sha256: str
    llama_cpp_source: Path
    llama_cpp_revision: str
    model: Path
    model_sha256: str
    workload: Path
    profiles: list[Profile]
    trials_per_cell: int = Field(default=30, strict=True, ge=1, le=500)
    warmup_requests: int = Field(default=1, strict=True, ge=1, le=10)
    startup_timeout_seconds: int = Field(default=180, strict=True, ge=1, le=600)
    request_timeout_seconds: int = Field(default=120, strict=True, ge=1, le=600)
    max_total_attempts: int = Field(default=10000, strict=True, ge=1, le=100000)
    concurrencies: list[StrictInt] = Field(default_factory=lambda: [1, 2, 4])
    phases: list[str] = Field(default_factory=lambda: ["cold", "warm"])
    budget_file: Path | None = None
    t17_export_dir: Path | None = None
    t17_selection_file: Path | None = None
    t17_quality_report: Path | None = None
    rag_report: Path | None = None

    @model_validator(mode="after")
    def checked(self):
        if (self.benchmark_version != BENCHMARK_VERSION or
                self.scope not in {"engineering_only", "target_candidate"} or
                not 1 <= len(self.profiles) <= 6 or
                len({(item.threads, item.context_tokens, item.max_output_tokens)
                     for item in self.profiles}) != len(self.profiles) or
                self.concurrencies != [1, 2, 4] or
                self.phases != ["cold", "warm"] or
                not HEX_SHA.fullmatch(self.server_sha256) or
                not HEX_SHA.fullmatch(self.model_sha256) or
                not re.fullmatch(r"[0-9a-f]{40}", self.llama_cpp_revision)):
            raise ValueError("T18 needs a bounded, pinned CPU profile matrix")
        return self


def _hardware() -> dict:
    cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8")
    meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
    cpu_blocks = [dict((key.strip(), value.strip()) for key, value in
                       (line.split(":", 1) for line in block.splitlines() if ":" in line))
                  for block in cpuinfo.strip().split("\n\n")]
    first = cpu_blocks[0]
    physical = {(block.get("physical id", "").strip(), block.get("core id", "").strip())
                for block in cpu_blocks if block.get("physical id") and block.get("core id")}
    memory = {key: int(value.strip().split()[0]) * 1024 for key, value in
              (line.split(":", 1) for line in meminfo.splitlines() if ":" in line)
              if key in {"MemTotal", "MemAvailable"}}
    memory_limit = Path("/sys/fs/cgroup/memory.max")
    limit_text = memory_limit.read_text(encoding="utf-8").strip() if memory_limit.is_file() else "max"
    cgroup_limit = int(limit_text) if limit_text.isdigit() else None
    return {"cpu_model": first.get("model name", first.get("Hardware", "unknown")),
            "physical_cores": len(physical) if physical else None,
            "logical_cores": os.cpu_count(), "isa_flags": first.get("flags", "").split(),
            "architecture": platform.machine(), "os": platform.system(),
            "kernel": platform.release(), "physical_ram_bytes": memory.get("MemTotal"),
            "available_ram_bytes_at_start": memory.get("MemAvailable"),
            "cpu_affinity_count": len(os.sched_getaffinity(0)) if hasattr(
                os, "sched_getaffinity") else None,
            "cgroup_memory_limit_bytes": cgroup_limit}


def _rss_hwm(pid: int) -> int | None:
    try:
        status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"^VmHWM:\s*(\d+)\s+kB$", status, re.MULTILINE)
    return int(match[1]) * 1024 if match else None


def _revision(path: Path) -> str:
    result = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], check=True,
                            capture_output=True, text=True, timeout=15)
    return result.stdout.strip()


def _workload(path: Path, *, require_output_upper: bool = False) -> tuple[list[dict], str]:
    content = path.read_bytes()
    rows = [json.loads(line) for line in content.splitlines() if line]
    if (not rows or len(rows) > 100 or any(not isinstance(row, dict) for row in rows) or
            any(not isinstance(row.get("id"), str) for row in rows) or
            len({row["id"] for row in rows}) != len(rows)):
        raise ValueError("T18 workload is empty, duplicated or too large")
    for row in rows:
        if "maximum_output_tokens" not in row and not require_output_upper:
            # Legacy engineering fixtures use the profile cap as their upper bound.
            # A target run requires an independently declared bucket maximum.
            row["maximum_output_tokens"] = 8192
        if (set(row) != {"id", "input_bucket", "output_bucket", "prompt",
                        "minimum_input_tokens", "maximum_input_tokens",
                        "minimum_output_tokens", "maximum_output_tokens"} or
                any(not isinstance(row[key], str) or not row[key].strip()
                    for key in ("id", "input_bucket", "output_bucket", "prompt")) or
                any(type(row[key]) is not int or row[key] < 1 for key in
                    ("minimum_input_tokens", "maximum_input_tokens", "minimum_output_tokens",
                     "maximum_output_tokens")) or
                row["minimum_input_tokens"] > row["maximum_input_tokens"] or
                row["minimum_output_tokens"] > row["maximum_output_tokens"]):
            raise ValueError("T18 workload case or length bucket is invalid")
    return rows, _sha(content)


def _target_gate(config: BenchmarkConfig, hardware: dict) -> dict | None:
    if config.scope == "engineering_only":
        return None
    if (config.budget_file is None or config.t17_export_dir is None or
            config.t17_selection_file is None or config.t17_quality_report is None or
            config.trials_per_cell < 30):
        raise ValueError("T18 target run lacks frozen budget, T17 selection or 30 trials")
    budget = _read(config.budget_file)
    if (budget.get("status") != "frozen_before_first_training" or
            not isinstance(budget.get("reviewer_id"), str) or not budget["reviewer_id"].strip() or
            not _review_time(budget.get("frozen_at"))):
        raise ValueError("T18 T01 targets were not explicitly frozen")
    targets = _validate_t01_targets(budget)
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
            targets["quantization"] not in {"q8_0", "q5_k_m", "q4_k_m"} or
            targets["concurrency"] not in config.concurrencies or
            targets["threads"] not in {profile.threads for profile in config.profiles}):
        raise ValueError("T18 host or tuning matrix differs from frozen T01 targets")
    if (config.request_timeout_seconds * 1000 > targets["timeout_ms"] or
            max(row["maximum_input_tokens"] for row in _workload(config.workload)[0]) >
            targets["input_tokens"] or
            not any(profile.context_tokens == targets["context_tokens"] and
                    profile.max_output_tokens == targets["output_tokens"]
                    for profile in config.profiles)):
        raise ValueError("T18 request length, timeout or context differs from frozen targets")
    export = _read(config.t17_export_dir / "manifest.json")
    stage = targets["quantization"]
    if (export.get("export_version") != EXPORT_VERSION or
            export.get("status") != "QUANTIZED_PENDING_REGRESSION" or
            export.get("quantized", {}).get(stage, {}).get("sha256") != config.model_sha256 or
            config.model.resolve() != (config.t17_export_dir / f"{stage}.gguf").resolve() or
            export.get("converter", {}).get("server_sha256") != config.server_sha256 or
            export.get("converter", {}).get("llama_cpp_revision") != config.llama_cpp_revision):
        raise ValueError("T18 target model is not the pinned T17 candidate")
    selection = _read(config.t17_selection_file)
    chain = ["f16_to_q8_0", "q8_0_to_q5_k_m", "q5_k_m_to_q4_k_m"][:(
        {"q8_0": 1, "q5_k_m": 2, "q4_k_m": 3}[stage])]
    stage_reports = selection.get("stage_reports")
    if not isinstance(stage_reports, dict) or set(stage_reports) != set(chain):
        raise ValueError("T18 selected quantization lacks every T17 stage report")
    report_hashes = {}
    for pair in chain:
        entry = stage_reports[pair]
        if (not isinstance(entry, dict) or set(entry) != {"path", "sha256"} or
                not isinstance(entry["path"], str) or not entry["path"]):
            raise ValueError("T18 T17 stage report path/hash declaration is incomplete")
        report_path = Path(entry["path"])
        report = _read(report_path)
        paths = report.get("evidence_paths")
        if not isinstance(paths, dict):
            raise ValueError("T18 T17 report lacks stage snapshots")
        refreshed = compare_stages(stage_pair=pair, left_dir=Path(paths["left_dir"]),
            right_dir=Path(paths["right_dir"]),
            left_reviews=Path(paths["left_reviews"]) if paths["left_reviews"] else None,
            right_reviews=Path(paths["right_reviews"]) if paths["right_reviews"] else None,
            gold_dir=Path(paths["gold_dir"]), export_dir=Path(paths["export_dir"]))
        if (refreshed != report or report.get("status") != "REVIEW_REQUIRED" or
                Path(paths["export_dir"]).resolve() != config.t17_export_dir.resolve() or
                report.get("route") != export.get("route") or
                report.get("case_count", 0) < 300 or
                _file_sha(report_path) != entry["sha256"]):
            raise ValueError("T18 T17 stage evidence is absent or changed")
        report_hashes[pair] = entry["sha256"]
    if (Path(stage_reports[chain[-1]]["path"]).resolve() !=
            config.t17_quality_report.resolve() or
            report.get("artifacts", {}).get(stage) != config.model_sha256 or
            selection.get("selection_version") != "t18-target-candidate-1" or
            selection.get("status") != "approved_after_t17_review" or
            selection.get("quantization") != stage or
            selection.get("model_sha256") != config.model_sha256 or
            selection.get("t17_export_manifest_sha256") != _file_sha(
                config.t17_export_dir / "manifest.json") or
            selection.get("t17_quality_report_sha256") != _file_sha(config.t17_quality_report) or
            selection.get("budget_sha256") != _file_sha(config.budget_file) or
            not isinstance(selection.get("reviewer_id"), str) or
            not selection["reviewer_id"].strip() or
            not _review_time(selection.get("approved_at"))):
        raise ValueError("T18 target candidate lacks verified T17 stage quality approval")
    rag_evidence = None
    if export.get("candidate") == "finetuned_rag":
        if config.rag_report is None:
            raise ValueError("T18 selected RAG candidate lacks separate retrieval overhead")
        from .t18_rag import RAG_VERSION

        rag = _read(config.rag_report / "manifest.json")
        raw_path = config.rag_report / "raw.jsonl"
        if (rag.get("rag_version") != RAG_VERSION or
                rag.get("status") != "RAG_OVERHEAD_MEASURED" or
                rag.get("summary", {}).get("status") != "MEASURED" or
                rag.get("workload_sha256") != _file_sha(config.workload) or
                rag.get("index_documents_sha256") != export.get(
                    "selected_inference_binding", {}).get("index_sha256") or
                not isinstance(rag.get("hardware"), dict) or
                any(rag["hardware"].get(key) != hardware.get(key) for key in (
                    "cpu_model", "physical_cores", "logical_cores", "isa_flags",
                    "architecture", "os", "kernel", "physical_ram_bytes",
                    "cpu_affinity_count", "cgroup_memory_limit_bytes")) or
                rag.get("files", {}).get("raw.jsonl", {}).get("sha256") != _file_sha(raw_path)):
            raise ValueError("T18 separate RAG overhead is missing or mismatched")
        rag_evidence = {"rag_report_sha256": _file_sha(config.rag_report / "manifest.json"),
                        "index_documents_sha256": rag["index_documents_sha256"]}
    return {"budget_sha256": _file_sha(config.budget_file),
            "t17_export_manifest_sha256": _file_sha(config.t17_export_dir / "manifest.json"),
            "t17_quality_report_sha256": _file_sha(config.t17_quality_report),
            "t17_selection_sha256": _file_sha(config.t17_selection_file), "targets": targets,
            "stage_quality_report_sha256": report_hashes,
            "rag_overhead": rag_evidence}


def preflight(config: BenchmarkConfig) -> dict:
    """Verify files, host, workload and target gates before starting llama-server."""
    if (_file_sha(config.server) != config.server_sha256 or
            _file_sha(config.model) != config.model_sha256 or
            not os.access(config.server, os.X_OK) or
            _revision(config.llama_cpp_source) != config.llama_cpp_revision):
        raise ValueError("T18 server/model bytes or llama.cpp revision changed")
    hardware = _hardware()
    workload, workload_sha = _workload(config.workload,
                                       require_output_upper=config.scope == "target_candidate")
    projected = len(workload) * len(config.profiles) * config.trials_per_cell * 10
    if projected > config.max_total_attempts:
        raise ValueError("T18 planned CPU attempts exceed the configured finite budget")
    targets = _target_gate(config, hardware)
    return {"benchmark_version": BENCHMARK_VERSION, "scope": config.scope,
            "config": config.model_dump(mode="json"), "hardware": hardware,
            "workload_sha256": workload_sha, "workload_count": len(workload),
            "projected_attempts": projected,
            "server_sha256": config.server_sha256, "model_sha256": config.model_sha256,
            "llama_cpp_revision": config.llama_cpp_revision, "target_gate": targets}


def _server_argv(config: BenchmarkConfig, profile: Profile, concurrency: int,
                 port: int) -> list[str]:
    return [str(config.server.resolve()), "--model", str(config.model.resolve()),
            "--host", "127.0.0.1", "--port", str(port), "--ctx-size",
            str(profile.context_tokens), "--threads", str(profile.threads),
            "--parallel", str(concurrency), "-ngl", "0", "--no-webui",
            "--no-warmup", "--reasoning", "off", "--reasoning-format", "none"]


def _server(config: BenchmarkConfig, profile: Profile, concurrency: int, log: Path):
    with socket.socket() as address:
        address.bind(("127.0.0.1", 0))
        port = address.getsockname()[1]
    argv = _server_argv(config, profile, concurrency, port)
    stream = log.open("wb")
    started = time.monotonic()
    process = subprocess.Popen(argv, stdout=stream, stderr=subprocess.STDOUT,
        env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    endpoint = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(trust_env=False, follow_redirects=False) as client:
            deadline = started + config.startup_timeout_seconds
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("T18 CPU llama-server exited during startup")
                try:
                    if client.get(endpoint + "/health", timeout=1).status_code == 200:
                        return process, stream, endpoint, argv, round((time.monotonic() - started) *
                                                                        1000, 3)
                except httpx.HTTPError:
                    pass
                time.sleep(0.25)
        raise TimeoutError("T18 CPU llama-server startup timed out")
    except BaseException:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        stream.close()
        raise


def _stop_server(process, stream) -> None:
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    stream.close()


def _request(client, endpoint: str, case: dict, profile: Profile,
             timeout_seconds: int, submitted_ns: int) -> dict:
    started_ns = time.monotonic_ns()
    payload = {"prompt": case["prompt"], "n_predict": profile.max_output_tokens,
               "temperature": 0, "seed": 17, "stream": True, "cache_prompt": False}
    result = measure_completion(client, endpoint, payload, timeout_seconds=timeout_seconds)
    result["client_queue_ms"] = round((started_ns - submitted_ns) / 1e6, 3)
    if result["status"] == "success":
        upper = min(case.get("maximum_output_tokens", profile.max_output_tokens),
                    profile.max_output_tokens)
        if (not case["minimum_input_tokens"] <= result["prompt_tokens"] <= case[
                "maximum_input_tokens"] or not case["minimum_output_tokens"] <= result[
                    "output_tokens"] <= upper):
            result["length_bucket_match"] = False
        else:
            result["length_bucket_match"] = True
    else:
        result["length_bucket_match"] = None
    return result


def _write_jsonl(path: Path, rows: list[dict]) -> dict:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                            for row in rows), encoding="utf-8")
    return {"sha256": _file_sha(path), "count": len(rows)}


def meets_target_budget(config: BenchmarkConfig, targets: dict, summary: dict,
                        records: list[dict], warmups: list[dict]) -> bool:
    """Evaluate the measured production profile against the frozen T01 limits."""
    target_cells = [group for group in summary["groups"] if group["key"]["threads"] ==
        targets["threads"] and group["key"]["concurrency"] == targets["concurrency"]
        and group["key"]["context_tokens"] == targets["context_tokens"] and
        group["key"]["max_output_tokens"] == targets["output_tokens"]]
    target_rows = [row for row in records if row["threads"] == targets["threads"] and
        row["concurrency"] == targets["concurrency"] and row["context_tokens"] ==
        targets["context_tokens"] and row["max_output_tokens"] == targets[
            "output_tokens"]]
    return (bool(target_cells) and all(item.get("status") == "success"
                                         for item in warmups) and
        all(group["coverage"] == "COMPLETE" and
        group["concurrency_evidence"]["all_requested_waves_observed"] is True and
        (group["key"]["phase"] != "cold" or group[
            "independent_cold_processes"] >= config.trials_per_cell) and
        group["counts"]["timeout"] == 0 and group["counts"]["failed"] == 0 and
        group["total_latency_ms_all_terminals"]["p95"] is not None and
        group["total_latency_ms_all_terminals"]["p95"] <= targets[
            "target_cpu_p95_latency_ms"] and
        group["total_latency_ms_all_terminals"]["p50"] <= targets[
            "target_cpu_p50_latency_ms"] and
        group["ttft_ms"]["p95"] is not None and
        group["ttft_ms"]["p95"] <= targets["first_token_p95_latency_ms"] and
        (group["key"]["phase"] != "cold" or
         (group["cold_start_ms"]["p95"] is not None and
          group["cold_start_ms"]["p95"] <= targets["cold_start_ms"])) and
        group["peak_rss_bytes"]["p95"] is not None and
        group["peak_rss_bytes"]["p95"] <= targets["peak_rss_bytes"]
        for group in target_cells) and all(row.get("length_bucket_match") is True
                                         for row in target_rows))


def verify_target_report(path: Path, budget_path: Path, model_path: Path) -> dict:
    """Recompute target eligibility from the original run and upstream snapshots."""
    report = _read(path)
    if (report.get("benchmark_version") != BENCHMARK_VERSION or
            report.get("measurement_version") != MEASUREMENT_VERSION or
            report.get("status") != "REVIEW_REQUIRED_TARGET_MEASURED" or
            report.get("scope") != "target_candidate"):
        raise ValueError("T18 report is not a current target measurement")
    config = BenchmarkConfig.model_validate(report.get("config"))
    if (config.scope != "target_candidate" or config.budget_file is None or
            config.budget_file.resolve() != budget_path.resolve() or
            config.model.resolve() != model_path.resolve() or
            config.model_sha256 != report.get("model_sha256") or
            _file_sha(model_path) != config.model_sha256 or
            _file_sha(config.server) != config.server_sha256 or
            report.get("server_sha256") != config.server_sha256 or
            report.get("llama_cpp_revision") != config.llama_cpp_revision):
        raise ValueError("T18 model, server or budget binding differs")
    code = {"measure": _file_sha(Path(__file__).with_name("t18_measure.py")),
            "benchmark": _file_sha(Path(__file__))}
    if report.get("measurement_code_sha256") != code:
        raise ValueError("T18 measurement code fingerprint differs")
    workload, workload_sha = _workload(config.workload, require_output_upper=True)
    projected = len(workload) * len(config.profiles) * config.trials_per_cell * 10
    if (report.get("workload_sha256") != workload_sha or
            report.get("workload_count") != len(workload) or
            report.get("projected_attempts") != projected or
            projected > config.max_total_attempts):
        raise ValueError("T18 frozen workload or count differs")
    gate = _target_gate(config, report["hardware"])
    if gate is None or gate != report.get("target_gate"):
        raise ValueError("T18 upstream target evidence differs")

    def rows(name: str) -> list[dict]:
        raw = path.with_name(name)
        receipt = report["files"][name]
        if _file_sha(raw) != receipt["sha256"]:
            raise ValueError(f"T18 {name} hash differs")
        values = [json.loads(line) for line in raw.read_text(encoding="utf-8").splitlines()]
        if len(values) != receipt["count"]:
            raise ValueError(f"T18 {name} count differs")
        return values

    records, warmups = rows("raw.jsonl"), rows("warmup.jsonl")
    expected_warmups = len(workload) * len(config.profiles) * 3 * config.warmup_requests
    if len(records) != projected or len(warmups) != expected_warmups:
        raise ValueError("T18 measurement omitted planned attempts")
    summary = summarize_records(records)
    if summary != report.get("summary") or not meets_target_budget(
            config, gate["targets"], summary, records, warmups):
        raise ValueError("T18 raw observations do not meet frozen targets")
    return report


def run(config: BenchmarkConfig, output_root: Path, version: str) -> dict:
    """Run the full cold/warm matrix; never turn engineering data into target acceptance."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid T18 benchmark version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T18 benchmark version already exists")
    evidence = preflight(config)
    workload, workload_sha = _workload(config.workload,
                                       require_output_upper=config.scope == "target_candidate")
    output_root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".t18-" + version + "-", dir=output_root))
    started_at = datetime.now(timezone.utc).isoformat()
    records, warmups = [], []
    active_server = None
    server_counter = 0
    try:
        for profile in config.profiles:
            for concurrency in config.concurrencies:
                for phase in config.phases:
                    for case in workload:
                        # Cold-start trials are distinct process launches, even at C=4.
                        waves = (config.trials_per_cell if phase == "cold" else
                                 math.ceil(config.trials_per_cell / concurrency))
                        persistent = None
                        for wave in range(waves):
                            if phase == "cold" or persistent is None:
                                server = _server(config, profile, concurrency,
                                    temporary / f"server-{len(records)}.log")
                                server_counter += 1
                                server_instance_id = f"server-{server_counter}"
                                active_server = server
                                if phase == "warm":
                                    persistent = server
                                process, stream, endpoint, argv, cold_start_ms = server
                                if phase == "warm":
                                    with httpx.Client(trust_env=False, follow_redirects=False) as client:
                                        for warmup_index in range(config.warmup_requests):
                                            warmup_deadline = threading.Event()

                                            def stop_warmup_on_deadline():
                                                warmup_deadline.set()
                                                if process.poll() is None:
                                                    process.kill()

                                            warmup_watchdog = threading.Timer(
                                                config.request_timeout_seconds,
                                                stop_warmup_on_deadline)
                                            warmup_watchdog.start()
                                            try:
                                                warmup = _request(client, endpoint, case, profile,
                                                    config.request_timeout_seconds,
                                                    time.monotonic_ns())
                                            finally:
                                                warmup_watchdog.cancel()
                                            warmup.update({"warmup_id": f"{case['id']}-{profile.threads}-"
                                                f"{concurrency}-{warmup_index}", "phase": "warmup",
                                                "excluded_from_measured_attempts": True})
                                            if warmup_deadline.is_set():
                                                warmup.update({"status": "timeout",
                                                    "error_code": "whole_warmup_deadline_exceeded"})
                                            warmups.append(warmup)
                                            if warmup["status"] != "success":
                                                raise RuntimeError("T18 warmup failed before measured wave")
                            else:
                                process, stream, endpoint, argv, cold_start_ms = persistent
                            deadline_fired = threading.Event()

                            def stop_on_deadline():
                                deadline_fired.set()
                                if process.poll() is None:
                                    process.kill()

                            # httpx read timeout is idle-only. Kill the owned server at an
                            # absolute wave deadline so trickling SSE cannot run forever.
                            watchdog = threading.Timer(config.request_timeout_seconds,
                                                       stop_on_deadline)
                            try:
                                count = (concurrency if phase == "cold" else
                                         min(concurrency, config.trials_per_cell -
                                             wave * concurrency))
                                watchdog.start()
                                with httpx.Client(trust_env=False, follow_redirects=False,
                                        limits=httpx.Limits(max_connections=concurrency)) as client:
                                    with ThreadPoolExecutor(max_workers=concurrency) as pool:
                                        barrier = threading.Barrier(count)

                                        def issue(submitted_ns):
                                            barrier.wait(timeout=config.request_timeout_seconds)
                                            return _request(client, endpoint, case, profile,
                                                config.request_timeout_seconds, submitted_ns)

                                        futures = [pool.submit(issue, time.monotonic_ns())
                                                   for _ in range(count)]
                                        batch = [future.result() for future in futures]
                                watchdog.cancel()
                                rss = _rss_hwm(process.pid)
                                for index, item in enumerate(batch):
                                    if deadline_fired.is_set():
                                        item.update({"status": "timeout",
                                                     "error_code": "whole_wave_deadline_exceeded",
                                                     "length_bucket_match": None})
                                    item.update({"attempt_id": f"{phase}-{case['id']}-{profile.threads}-"
                                        f"{profile.context_tokens}-{profile.max_output_tokens}-"
                                        f"{concurrency}-{wave}-{index}",
                                        "phase": phase, "input_bucket": case["input_bucket"],
                                        "output_bucket": case["output_bucket"],
                                        "concurrency": concurrency, "threads": profile.threads,
                                        "context_tokens": profile.context_tokens,
                                        "max_output_tokens": profile.max_output_tokens,
                                        "case_id": case["id"], "cold_start_ms": cold_start_ms if
                                        phase == "cold" else None, "peak_rss_bytes": rss,
                                        "wave_id": f"{phase}-{case['id']}-{profile.threads}-"
                                            f"{profile.context_tokens}-{profile.max_output_tokens}-"
                                            f"{concurrency}-{wave}",
                                        "wave_expected_concurrency": count,
                                        "server_instance_id": server_instance_id,
                                        "server_pid": process.pid,
                                        "whole_wave_deadline_seconds": config.request_timeout_seconds,
                                        "server_argv": argv, "gpu_layers": 0,
                                        "local_only": True})
                                    records.append(item)
                            finally:
                                watchdog.cancel()
                                if phase == "cold":
                                    _stop_server(process, stream)
                                    active_server = None
                                elif deadline_fired.is_set() or process.poll() is not None:
                                    _stop_server(process, stream)
                                    active_server = None
                                    persistent = None
                        if persistent is not None:
                            _stop_server(persistent[0], persistent[1])
                            active_server = None
        if (_file_sha(config.workload) != workload_sha or
                _file_sha(config.model) != config.model_sha256 or
                _file_sha(config.server) != config.server_sha256):
            raise ValueError("T18 workload or binary changed during benchmark")
        summary = summarize_records(records)
        files = {"raw.jsonl": _write_jsonl(temporary / "raw.jsonl", records),
                 "warmup.jsonl": _write_jsonl(temporary / "warmup.jsonl", warmups)}
        if config.scope == "target_candidate":
            passed = meets_target_budget(config, evidence["target_gate"]["targets"],
                                         summary, records, warmups)
            status = "REVIEW_REQUIRED_TARGET_MEASURED" if passed else "TARGET_BUDGET_FAILED"
        else:
            status = "ENGINEERING_ONLY_NO_TARGET_ACCEPTANCE"
        result = {**evidence, "version": version, "status": status,
                  "measurement_version": MEASUREMENT_VERSION,
                  "measurement_code_sha256": {
                      "measure": _file_sha(Path(__file__).with_name("t18_measure.py")),
                      "benchmark": _file_sha(Path(__file__))},
                  "started_at": started_at,
                  "summary": summary, "files": files,
                  "recommended_configuration": None,
                  "manual_decision_required": True,
                  "rag_overhead": (evidence["target_gate"]["rag_overhead"]
                                   if evidence["target_gate"] else
                                   {"status": "NOT_MEASURED_SEPARATELY"})}
        (temporary / "manifest.json").write_text(json.dumps(result, ensure_ascii=False,
            sort_keys=True, indent=2) + "\n", encoding="utf-8")
        temporary.rename(target)
        return result
    except BaseException:
        if active_server is not None:
            _stop_server(active_server[0], active_server[1])
        # Preserve partial raw measurements for diagnosis but never publish a run manifest.
        _write_jsonl(temporary / "raw.partial.jsonl", records)
        _write_jsonl(temporary / "warmup.partial.jsonl", warmups)
        raise
