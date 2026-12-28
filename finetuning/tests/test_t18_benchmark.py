"""Self-authored T18 runner gates and deterministic Toy control flow."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

import recipe_distillation.t18_benchmark as benchmark
from recipe_distillation.t18_measure import MEASUREMENT_VERSION


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture(tmp_path, monkeypatch, *, scope="engineering_only"):
    server = tmp_path / "llama-server"
    server.write_bytes(b"self-authored server")
    server.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"self-authored GGUF fixture")
    workload = tmp_path / "workload.jsonl"
    workload.write_text(json.dumps({"id": "fixture-1", "input_bucket": "short",
        "output_bucket": "short", "prompt": "<|im_start|>user\n青柠豆腐<|im_end|>",
        "minimum_input_tokens": 1, "maximum_input_tokens": 100,
        "minimum_output_tokens": 1, "maximum_output_tokens": 32}, ensure_ascii=False) + "\n")
    config = benchmark.BenchmarkConfig.model_validate({
        "scope": scope, "server": str(server), "server_sha256": _sha(server),
        "llama_cpp_source": str(tmp_path), "llama_cpp_revision": "a" * 40,
        "model": str(model), "model_sha256": _sha(model), "workload": str(workload),
        "profiles": [{"threads": 4, "context_tokens": 512, "max_output_tokens": 32}],
        "trials_per_cell": 1, "request_timeout_seconds": 10})
    monkeypatch.setattr(benchmark, "_revision", lambda _: "a" * 40)
    monkeypatch.setattr(benchmark, "_hardware", lambda: {
        "cpu_model": "Toy CPU", "physical_cores": 4, "logical_cores": 8,
        "isa_flags": ["sse4_2"], "architecture": "x86_64", "os": "Linux",
        "kernel": "toy", "physical_ram_bytes": 1000,
        "available_ram_bytes_at_start": 900})
    return config


def test_preflight_pins_local_files_and_rejects_missing_target_proof(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    proof = benchmark.preflight(config)
    assert proof["scope"] == "engineering_only" and proof["target_gate"] is None
    assert proof["hardware"]["cpu_model"] == "Toy CPU"
    config.scope = "target_candidate"
    with pytest.raises(ValueError, match="frozen budget"):
        benchmark.preflight(config)
    config.scope = "engineering_only"
    config.model.write_bytes(b"changed bytes")
    with pytest.raises(ValueError, match="changed"):
        benchmark.preflight(config)


def test_cpu_only_command_and_profile_matrix_are_bounded(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    argv = benchmark._server_argv(config, config.profiles[0], 4, 32123)
    assert argv[argv.index("-ngl") + 1] == "0"
    assert argv[argv.index("--parallel") + 1] == "4"
    assert argv[argv.index("--host") + 1] == "127.0.0.1"
    with pytest.raises(ValidationError):
        benchmark.BenchmarkConfig.model_validate({**config.model_dump(),
                                                  "concurrencies": [1, 4]})
    with pytest.raises(ValidationError):
        benchmark.BenchmarkConfig.model_validate({**config.model_dump(),
                                                  "trials_per_cell": float("nan")})


def test_target_q5_requires_prior_q8_quality_snapshot(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    candidate = export_dir / "q5_k_m.gguf"
    candidate.write_bytes(config.model.read_bytes())
    config.model = candidate
    config.model_sha256 = _sha(candidate)
    config.scope = "target_candidate"
    config.trials_per_cell = 30
    config.t17_export_dir = export_dir
    config.budget_file = tmp_path / "budget.json"
    config.t17_selection_file = tmp_path / "selection.json"
    config.t17_quality_report = tmp_path / "quality.json"
    config.budget_file.write_text(json.dumps({"status": "frozen_before_first_training",
        "reviewer_id": "fixture", "frozen_at": "2026-11-29T00:00:00Z"}))
    (export_dir / "manifest.json").write_text(json.dumps({
        "export_version": benchmark.EXPORT_VERSION,
        "status": "QUANTIZED_PENDING_REGRESSION", "route": "direct",
        "quantized": {"q5_k_m": {"sha256": config.model_sha256}},
        "converter": {"server_sha256": config.server_sha256,
                      "llama_cpp_revision": config.llama_cpp_revision}}))
    config.t17_selection_file.write_text(json.dumps({"stage_reports": {
        "q8_0_to_q5_k_m": {"path": str(config.t17_quality_report), "sha256": "b" * 64}}}))
    monkeypatch.setattr(benchmark, "_validate_t01_targets", lambda _budget: {
        "target_cpu_model": "Toy CPU", "target_cpu_cores": 4,
        "target_cpu_isa": "sse4_2", "target_os": "Linux",
        "target_physical_ram_bytes": 1000, "target_available_ram_bytes": 800,
        "llama_cpp_revision": config.llama_cpp_revision, "quantization": "q5_k_m",
        "concurrency": 1, "threads": 4, "timeout_ms": 10000,
        "input_tokens": 100, "output_tokens": 32, "context_tokens": 512})
    with pytest.raises(ValueError, match="every T17 stage report"):
        benchmark.preflight(config)


def test_actual_output_above_profile_or_bucket_cap_is_mismatch(monkeypatch):
    profile = benchmark.Profile(threads=1, context_tokens=512, max_output_tokens=32)
    monkeypatch.setattr(benchmark, "measure_completion", lambda *_args, **_kwargs: {
        "status": "success", "prompt_tokens": 10, "output_tokens": 33})
    case = {"prompt": "自编", "minimum_input_tokens": 1,
            "maximum_input_tokens": 100, "minimum_output_tokens": 1,
            "maximum_output_tokens": 16}
    assert benchmark._request(None, "http://127.0.0.1:1", case, profile, 1,
                              benchmark.time.monotonic_ns())["length_bucket_match"] is False
    case["maximum_output_tokens"] = 64
    assert benchmark._request(None, "http://127.0.0.1:1", case, profile, 1,
                              benchmark.time.monotonic_ns())["length_bucket_match"] is False


def test_warmup_runs_under_absolute_deadline(tmp_path, monkeypatch):
    config = _fixture(tmp_path, monkeypatch)
    active = False

    class Timer:
        def __init__(self, _seconds, _callback):
            pass

        def start(self):
            nonlocal active
            active = True

        def cancel(self):
            nonlocal active
            active = False

    class Process:
        pid = 1

        def poll(self):
            return None

    def request(_client, _endpoint, case, *_args):
        assert active, "warmup ran outside absolute deadline"
        return {"measurement_version": MEASUREMENT_VERSION, "status": "success",
                "request": {"prompt": case["prompt"]}, "total_ms": 10,
                "ttft_ms": 2, "prompt_tokens": 10, "output_tokens": 2,
                "length_bucket_match": True}

    monkeypatch.setattr(benchmark.threading, "Timer", Timer)
    monkeypatch.setattr(benchmark, "_server", lambda *_: (
        Process(), None, "http://127.0.0.1:1", ["toy", "-ngl", "0"], 5.0))
    monkeypatch.setattr(benchmark, "_stop_server", lambda *_: None)
    monkeypatch.setattr(benchmark, "_rss_hwm", lambda _pid: 1000)
    monkeypatch.setattr(benchmark, "_request", request)
    benchmark.run(config, tmp_path / "runs", "toy-deadline")


def test_toy_run_writes_replayable_engineering_rows_without_target_acceptance(tmp_path,
                                                                             monkeypatch):
    config = _fixture(tmp_path, monkeypatch)

    class Process:
        pid = 1

        def poll(self):
            return None

    monkeypatch.setattr(benchmark, "_server", lambda *_args: (
        Process(), None, "http://127.0.0.1:1", ["toy", "-ngl", "0"], 50.0))
    monkeypatch.setattr(benchmark, "_stop_server", lambda *_args: None)
    monkeypatch.setattr(benchmark, "_rss_hwm", lambda _pid: 1000)

    def fake_request(_client, _endpoint, case, _profile, _timeout, _submitted):
        return {"measurement_version": MEASUREMENT_VERSION, "status": "success",
                "request": {"prompt": case["prompt"]}, "total_ms": 100.0, "ttft_ms": 20.0,
                "prompt_tokens": 10, "output_tokens": 5, "length_bucket_match": True,
                "client_queue_ms": 0.0, "prompt_tokens_per_second": 200.0,
                "decode_tokens_per_second": 20.0, "unattributed_ms": 10.0}

    monkeypatch.setattr(benchmark, "_request", fake_request)
    report = benchmark.run(config, tmp_path / "reports", "toy-v1")
    assert report["status"] == "ENGINEERING_ONLY_NO_TARGET_ACCEPTANCE"
    assert report["summary"]["status"] == "INCOMPLETE"
    assert report["summary"]["total_attempts"] == 10
    assert report["files"]["raw.jsonl"]["count"] == 10
    assert report["recommended_configuration"] is None
    raw_rows = [json.loads(line) for line in (tmp_path / "reports/toy-v1/raw.jsonl").read_text(
        encoding="utf-8").splitlines()]
    assert all(row.get("wave_id") and row.get("server_instance_id") and
               row.get("server_pid") == 1 for row in raw_rows)
    cold_c4 = next(group for group in report["summary"]["groups"] if group["key"][
        "phase"] == "cold" and group["key"]["concurrency"] == 4)
    assert cold_c4["attempts"] == 4 and cold_c4["independent_cold_processes"] == 1
    script = Path(__file__).resolve().parents[1] / "scripts/benchmark_cpu.py"
    replay = subprocess.run([sys.executable, str(script), "replay", "--run-dir",
        str(tmp_path / "reports/toy-v1")], capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": "backend:finetuning/src"}, check=True)
    assert json.loads(replay.stdout)["status"] == "REPLAY_MATCH"
    manifest_path = tmp_path / "reports/toy-v1/manifest.json"
    saved_manifest = json.loads(manifest_path.read_text())
    legacy = {**saved_manifest, "benchmark_version": "t18-cpu-1.0"}
    manifest_path.write_text(json.dumps(legacy))
    rejected_legacy = subprocess.run([sys.executable, str(script), "replay", "--run-dir",
        str(tmp_path / "reports/toy-v1")], capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": "backend:finetuning/src"})
    assert rejected_legacy.returncode != 0 and "version mismatch" in rejected_legacy.stderr
    manifest_path.write_text(json.dumps(saved_manifest))
    raw = tmp_path / "reports/toy-v1/raw.jsonl"
    raw.write_text(raw.read_text() + "{}\n")
    rejected = subprocess.run([sys.executable, str(script), "replay", "--run-dir",
        str(tmp_path / "reports/toy-v1")], capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": "backend:finetuning/src"})
    assert rejected.returncode != 0 and "SHA differs" in rejected.stderr
    with pytest.raises(FileExistsError):
        benchmark.run(config, tmp_path / "reports", "toy-v1")
