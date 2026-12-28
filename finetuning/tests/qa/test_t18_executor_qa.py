"""Independent T18 executor guards with self-authored files and no model process."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from recipe_distillation import t18_benchmark as benchmark
from recipe_distillation import t18_rag as rag
from recipe_distillation.t18_measure import MEASUREMENT_VERSION, summarize_records


def _fixture(tmp_path, monkeypatch):
    server = tmp_path / "llama-server"
    server.write_text("self-authored executable")
    server.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"self-authored model")
    workload = tmp_path / "workload.jsonl"
    workload.write_text(json.dumps({
        "id": "self-authored-1", "input_bucket": "short", "output_bucket": "short",
        "prompt": "<|im_start|>user\n自编菜<|im_end|>", "minimum_input_tokens": 1,
        "maximum_input_tokens": 100, "minimum_output_tokens": 1}) + "\n")
    config = benchmark.BenchmarkConfig.model_validate({
        "scope": "engineering_only", "server": str(server),
        "server_sha256": hashlib.sha256(server.read_bytes()).hexdigest(),
        "llama_cpp_source": str(tmp_path), "llama_cpp_revision": "a" * 40,
        "model": str(model), "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        "workload": str(workload), "profiles": [{"threads": 1,
        "context_tokens": 512, "max_output_tokens": 32}], "trials_per_cell": 1,
        "request_timeout_seconds": 1})
    monkeypatch.setattr(benchmark, "_revision", lambda _: "a" * 40)
    monkeypatch.setattr(benchmark, "_hardware", lambda: {"cpu_model": "Toy CPU"})
    return config


def _toy_result(case):
    return {"measurement_version": MEASUREMENT_VERSION, "status": "success",
            "request": {"prompt": case["prompt"]}, "total_ms": 10, "ttft_ms": 2,
            "prompt_tokens": 10, "output_tokens": 2, "length_bucket_match": True}


def test_wave_deadline_marks_all_started_attempts_timeout_and_replayable(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)

    class Process:
        pid = 1

        def __init__(self):
            self.killed = False

        def poll(self):
            return 1 if self.killed else None

        def kill(self):
            self.killed = True

    processes = []

    def server(*_args):
        process = Process()
        processes.append(process)
        return process, None, "http://127.0.0.1:1", ["toy", "-ngl", "0"], 5.0

    class ImmediateDeadline:
        def __init__(self, _seconds, callback):
            self.callback = callback

        def start(self):
            if self.callback.__name__ == "stop_on_deadline":
                self.callback()

        def cancel(self):
            pass

    monkeypatch.setattr(benchmark, "_server", server)
    monkeypatch.setattr(benchmark, "_stop_server", lambda *_: None)
    monkeypatch.setattr(benchmark, "_rss_hwm", lambda _pid: 1000)
    monkeypatch.setattr(benchmark.threading, "Timer", ImmediateDeadline)
    monkeypatch.setattr(benchmark, "_request", lambda _client, _endpoint, case, *_args:
                        _toy_result(case))
    report = benchmark.run(config, tmp_path / "runs", "self-authored")
    rows = [json.loads(line) for line in (tmp_path / "runs/self-authored/raw.jsonl").read_text(
        ).splitlines()]
    assert len(rows) == report["summary"]["total_attempts"] == 10
    assert all(row["status"] == "timeout" and row["error_code"] ==
               "whole_wave_deadline_exceeded" for row in rows)
    assert all(process.killed for process in processes)
    assert report["status"] == "ENGINEERING_ONLY_NO_TARGET_ACCEPTANCE"
    run_dir = tmp_path / "runs/self-authored"
    script = Path(__file__).resolve().parents[2] / "scripts/benchmark_cpu.py"
    command = [sys.executable, str(script), "replay", "--run-dir", str(run_dir)]
    environment = {**os.environ, "PYTHONPATH": "backend:finetuning/src"}
    replay = subprocess.run(command, capture_output=True, text=True,
                            env=environment, check=False)
    assert replay.returncode == 0 and json.loads(replay.stdout)["status"] == "REPLAY_MATCH"
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["summary"]["total_attempts"] = 0
    manifest_path.write_text(json.dumps(manifest))
    tampered = subprocess.run(command, capture_output=True, text=True,
                              env=environment, check=False)
    assert tampered.returncode == 2 and "replay differs" in tampered.stderr


def test_stop_server_escalates_and_reaps_after_terminate_timeout():
    class Process:
        terminated = False
        killed = False
        waits = 0

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

        def wait(self, timeout):
            assert timeout == 5
            self.waits += 1
            if self.waits == 1:
                raise subprocess.TimeoutExpired("toy server", timeout)
            return -9

    class Stream:
        closed = False

        def close(self):
            self.closed = True

    process, stream = Process(), Stream()
    benchmark._stop_server(process, stream)
    assert process.terminated and process.killed and process.waits == 2
    assert stream.closed


def test_warmup_request_has_a_hard_deadline(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    active_deadline = False

    class Process:
        pid = 1

        def poll(self):
            return None

    class Timer:
        def __init__(self, _seconds, _callback):
            pass

        def start(self):
            nonlocal active_deadline
            active_deadline = True

        def cancel(self):
            nonlocal active_deadline
            active_deadline = False

    def request(_client, _endpoint, case, *_args):
        assert active_deadline, "warmup has no total request deadline"
        return _toy_result(case)

    monkeypatch.setattr(benchmark, "_server", lambda *_: (
        Process(), None, "http://127.0.0.1:1", ["toy"], 1.0))
    monkeypatch.setattr(benchmark, "_stop_server", lambda *_: None)
    monkeypatch.setattr(benchmark, "_rss_hwm", lambda _pid: 1)
    monkeypatch.setattr(benchmark.threading, "Timer", Timer)
    monkeypatch.setattr(benchmark, "_request", request)
    benchmark.run(config, tmp_path / "runs", "self-authored")


def test_failed_warmup_stops_before_measured_wave_and_preserves_partial_receipt(
        tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    processes = []
    stopped = []

    class Process:
        pid = 1

        def __init__(self):
            self.killed = False

        def poll(self):
            return 1 if self.killed else None

        def kill(self):
            self.killed = True

    def server(*_args):
        process = Process()
        processes.append(process)
        return process, None, "http://127.0.0.1:1", ["toy", "-ngl", "0"], 5.0

    class WarmupDeadline:
        def __init__(self, _seconds, callback):
            self.callback = callback

        def start(self):
            if self.callback.__name__ == "stop_warmup_on_deadline":
                self.callback()

        def cancel(self):
            pass

    monkeypatch.setattr(benchmark, "_server", server)
    monkeypatch.setattr(benchmark, "_stop_server", lambda process, _stream: stopped.append(
        process))
    monkeypatch.setattr(benchmark, "_rss_hwm", lambda _pid: 1000)
    monkeypatch.setattr(benchmark.threading, "Timer", WarmupDeadline)
    monkeypatch.setattr(benchmark, "_request", lambda _client, _endpoint, case, *_args:
                        _toy_result(case))
    output_root = tmp_path / "runs"
    with pytest.raises(RuntimeError, match="warmup failed"):
        benchmark.run(config, output_root, "failure")
    partial_dirs = list(output_root.glob(".t18-failure-*"))
    assert len(partial_dirs) == 1 and not (output_root / "failure").exists()
    raw = (partial_dirs[0] / "raw.partial.jsonl").read_text().splitlines()
    warm = [json.loads(line) for line in (partial_dirs[0] /
            "warmup.partial.jsonl").read_text().splitlines()]
    assert len(raw) == 1  # only the prior cold C1 attempt was measured
    assert len(warm) == 1 and warm[0]["status"] == "timeout"
    assert warm[0]["error_code"] == "whole_warmup_deadline_exceeded"
    assert warm[0]["excluded_from_measured_attempts"] is True
    assert len(stopped) == 2 and processes[-1].killed


def test_actual_output_over_profile_cap_is_not_a_bucket_match(tmp_path, monkeypatch):
    profile = benchmark.Profile(threads=1, context_tokens=512, max_output_tokens=32)
    monkeypatch.setattr(benchmark, "measure_completion", lambda *_args, **_kwargs: {
        "status": "success", "prompt_tokens": 10, "output_tokens": 33})
    result = benchmark._request(None, "http://127.0.0.1:1", {
        "prompt": "自编", "minimum_input_tokens": 1, "maximum_input_tokens": 100,
        "minimum_output_tokens": 1}, profile, 1, benchmark.time.monotonic_ns())
    assert result["length_bucket_match"] is False


def test_target_requires_explicit_output_upper_and_checks_both_bounds(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="length bucket is invalid"):
        benchmark._workload(config.workload, require_output_upper=True)
    case = json.loads(config.workload.read_text())
    case["maximum_output_tokens"] = 8
    config.workload.write_text(json.dumps(case) + "\n")
    rows, _ = benchmark._workload(config.workload, require_output_upper=True)
    assert rows[0]["maximum_output_tokens"] == 8
    profile = benchmark.Profile(threads=1, context_tokens=512, max_output_tokens=32)
    for output_tokens, expected_match in ((0, False), (1, True), (8, True), (9, False)):
        monkeypatch.setattr(benchmark, "measure_completion", lambda *_args, **_kwargs: {
            "status": "success", "prompt_tokens": 10, "output_tokens": output_tokens})
        result = benchmark._request(None, "http://127.0.0.1:1", rows[0], profile,
                                    1, benchmark.time.monotonic_ns())
        assert result["length_bucket_match"] is expected_match


def test_overlap_and_cold_uncertainty_are_grouped_by_observed_wave():
    rows = []
    for wave, cold_ms in ((0, 100), (1, 200)):
        for request in range(4):
            rows.append({"measurement_version": MEASUREMENT_VERSION,
                         "attempt_id": f"{wave}-{request}", "status": "success",
                         "phase": "cold", "input_bucket": "short", "output_bucket": "short",
                         "threads": 1, "context_tokens": 512, "max_output_tokens": 32,
                         "concurrency": 4, "wave_id": f"wave-{wave}",
                         "wave_expected_concurrency": 4,
                         "server_instance_id": f"server-{wave}",
                         "cold_start_ms": cold_ms, "total_ms": 10,
                         "started_monotonic_ns": wave * 1000 + request,
                         "ended_monotonic_ns": wave * 1000 + 100 + request})
    group = summarize_records(rows, minimum_attempts=8)["groups"][0]
    assert group["attempts"] == 8 and group["independent_cold_processes"] == 2
    assert group["cold_start_ms"]["observed"] == 2
    assert group["cold_start_ms"]["p95_ci95"] == [100, 200]
    assert group["concurrency_evidence"]["all_requested_waves_observed"] is True
    rows[3]["started_monotonic_ns"] = rows[2]["ended_monotonic_ns"]
    group = summarize_records(rows, minimum_attempts=8)["groups"][0]
    assert group["concurrency_evidence"]["all_requested_waves_observed"] is False
    assert group["concurrency_evidence"]["waves"][0]["max_in_flight"] == 3
    del rows[0]["ended_monotonic_ns"]
    assert summarize_records(rows, minimum_attempts=8)["groups"][0][
        "concurrency_evidence"]["all_requested_waves_observed"] is None


def test_rag_overhead_rejects_nonexperiment_index(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    queries = tmp_path / "queries.jsonl"
    queries.write_text(json.dumps({"id": "self-authored-1", "text": "自编菜"}) + "\n")
    monkeypatch.setattr(rag, "load_index", lambda _: ([{"document_id": "fixture"}], object(),
        {"document_count": 1, "catalog_sha256": "catalog", "documents_sha256": "index",
         "experiment_eligible": False, "purpose": "unreviewed"}))
    monkeypatch.setattr(rag, "alias_map", lambda _: ({}, "catalog"))
    monkeypatch.setattr(rag, "_hardware", lambda: {"cpu_model": "Toy CPU"})
    monkeypatch.setattr(rag, "query", lambda *_: {"results": []})
    with pytest.raises(ValueError, match="eligible|reviewed|experiment"):
        rag.run_rag(index_dir=tmp_path / "index", catalog=tmp_path / "catalog",
                    workload=config.workload, queries_file=queries,
                    output_root=tmp_path / "rag", version="self-authored",
                    trials_per_case=1)


def test_q4_target_gate_requires_all_prior_quantization_comparisons(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    candidate = export_dir / "q4_k_m.gguf"
    candidate.write_bytes(config.model.read_bytes())
    config.model = candidate
    config.model_sha256 = hashlib.sha256(candidate.read_bytes()).hexdigest()
    config.scope = "target_candidate"
    config.trials_per_cell = 30
    config.budget_file = tmp_path / "budget.json"
    config.budget_file.write_text(json.dumps({"status": "frozen_before_first_training",
        "reviewer_id": "self-authored", "frozen_at": "2026-11-29T00:00:00Z"}))
    config.t17_export_dir = export_dir
    (export_dir / "manifest.json").write_text(json.dumps({
        "export_version": benchmark.EXPORT_VERSION,
        "status": "QUANTIZED_PENDING_REGRESSION", "route": "direct",
        "quantized": {"q4_k_m": {"sha256": config.model_sha256}},
        "converter": {"server_sha256": config.server_sha256,
                      "llama_cpp_revision": config.llama_cpp_revision}}))
    config.t17_selection_file = tmp_path / "selection.json"
    config.t17_quality_report = tmp_path / "final-quality.json"
    config.t17_selection_file.write_text(json.dumps({"stage_reports": {
        "q5_k_m_to_q4_k_m": {"path": str(config.t17_quality_report),
                            "sha256": "a" * 64}}}))
    monkeypatch.setattr(benchmark, "_validate_t01_targets", lambda _budget: {
        "target_cpu_model": "Toy CPU", "target_cpu_cores": 4,
        "target_cpu_isa": "sse4_2", "target_os": "Linux",
        "target_physical_ram_bytes": 1000, "target_available_ram_bytes": 800,
        "llama_cpp_revision": config.llama_cpp_revision, "quantization": "q4_k_m",
        "concurrency": 1, "threads": 1, "timeout_ms": 1000,
        "input_tokens": 100, "output_tokens": 32, "context_tokens": 512})
    hardware = {"cpu_model": "Toy CPU", "physical_cores": 4,
                "isa_flags": ["sse4_2"], "architecture": "x86_64", "os": "Linux",
                "physical_ram_bytes": 1000, "available_ram_bytes_at_start": 900,
                "cpu_affinity_count": 4, "cgroup_memory_limit_bytes": None}
    with pytest.raises(ValueError, match="every T17 stage report"):
        benchmark._target_gate(config, hardware)
