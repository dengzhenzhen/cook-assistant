"""Self-authored SSE timing and raw-denominator tests, not target CPU evidence."""

import hashlib
import json
import time

import httpx
import pytest

from recipe_distillation.t18_measure import (
    MEASUREMENT_VERSION,
    SSEMeasurement,
    measure_completion,
    summarize_records,
)

PROMPT = "<|im_start|>user\n青柠豆腐<|im_end|>\n<|im_start|>assistant\n"


def _event(body):
    return "data: " + json.dumps(body, ensure_ascii=False)


def _final(prompt=PROMPT):
    return {"stop": True, "content": "", "prompt": prompt, "truncated": False,
            "stop_type": "eos", "tokens_evaluated": 42, "tokens_predicted": 2,
            "timings": {"prompt_n": 42, "prompt_ms": 100.0,
                        "predicted_n": 2, "predicted_ms": 80.0}}


def test_sse_first_real_content_and_final_timings_are_separate():
    collector = SSEMeasurement(PROMPT, 0)
    for line, stamp in ((_event({"stop": False, "content": "青"}), 100_000_000),
                        ("", 100_000_000),
                        (_event({"stop": False, "content": "柠"}), 150_000_000),
                        ("", 150_000_000),
                        (_event(_final()), 300_000_000), ("", 300_000_000)):
        collector.feed(line, stamp)
    result = collector.result(330_000_000)
    assert result["ttft_ms"] == 100 and result["total_ms"] == 330
    assert result["prompt_tokens_per_second"] == 420
    assert result["decode_tokens_per_second"] == 25
    assert result["server_queue_ms"] is None
    assert result["response_content_sha256"] == hashlib.sha256("青柠".encode()).hexdigest()
    assert result["response_content_bytes"] == len("青柠".encode())
    assert len(result["events"]) == 3 and "content" not in result["events"][0]


def test_stream_request_records_prompt_mismatch_as_failed_attempt():
    def transport(request):
        assert request.url.host == "127.0.0.1"
        assert json.loads(request.content)["cache_prompt"] is False
        stream = "\n".join([_event({"stop": False, "content": "青"}), "",
                            _event(_final(prompt="另一个请求")), "", ""])
        return httpx.Response(200, text=stream)

    ticks = iter(range(0, 1_000_000_000, 100_000_000))
    with httpx.Client(transport=httpx.MockTransport(transport), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:8080", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=2, clock_ns=lambda: next(ticks))
    assert row["status"] == "failed"
    assert row["started_monotonic_ns"] < row["ended_monotonic_ns"]
    assert "different prompt" in row["error_detail"]
    assert row["request"]["prompt"] == PROMPT
    assert row["http_status"] == 200 and len(row["events"]) == 2


def test_stream_timeout_keeps_failed_denominator():
    def timeout(request):
        raise httpx.ReadTimeout("self-authored timeout", request=request)

    ticks = iter(range(0, 1_000_000_000, 100_000_000))
    with httpx.Client(transport=httpx.MockTransport(timeout), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:8080", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=2, clock_ns=lambda: next(ticks))
    assert row["status"] == "timeout" and row["total_ms"] == 100
    assert row["ttft_ms"] is None


def test_final_only_content_sets_observed_ttft():
    collector = SSEMeasurement(PROMPT, 0)
    collector.feed(_event({**_final(), "content": "迟到的首 token"}), 80_000_000)
    collector.feed("", 80_000_000)
    result = collector.result(100_000_000)
    assert result["ttft_ms"] == 80 and result["ttft_observed"] is True
    assert result["response_content_sha256"] == hashlib.sha256("迟到的首 token".encode()).hexdigest()


def test_read_timeout_after_first_chunk_preserves_observed_ttft():
    class Interrupted(httpx.SyncByteStream):
        def __iter__(self):
            yield (_event({"stop": False, "content": "已到达"}) + "\n\n").encode()
            raise httpx.ReadTimeout("self-authored idle timeout")

    def transport(request):
        return httpx.Response(200, stream=Interrupted())

    ticks = iter(range(0, 1_000_000_000, 100_000_000))
    with httpx.Client(transport=httpx.MockTransport(transport), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:8080", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=2, clock_ns=lambda: next(ticks))
    assert row["status"] == "timeout"
    assert row["ttft_ms"] == 100
    assert row["events"][0]["content_bytes"] == len("已到达".encode())


def test_slow_trickling_stream_hits_total_deadline_despite_each_chunk_arriving():
    class SlowChunks(httpx.SyncByteStream):
        def __iter__(self):
            for index in range(3):
                time.sleep(0.035)
                yield (_event({"stop": False, "content": f"字{index}"}) + "\n\n").encode()
            yield (_event(_final()) + "\n\n").encode()

    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, stream=SlowChunks())), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:8080", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=0.06)
    assert row["status"] == "timeout"
    assert row["error_code"] == "whole_request_deadline_exceeded"
    assert row["ttft_ms"] is not None and row["ttft_ms"] < 60
    assert row["ended_monotonic_ns"] - row["started_monotonic_ns"] >= 60_000_000
    assert len(row["events"]) >= 1


def _row(number, status="success"):
    return {"measurement_version": MEASUREMENT_VERSION, "attempt_id": f"fixture-{number}",
            "phase": "warm", "input_bucket": "short", "output_bucket": "short",
            "concurrency": 2, "threads": 4, "context_tokens": 512,
            "max_output_tokens": 32, "status": status, "total_ms": 100 + number,
            "ttft_ms": 20 + number if status == "success" else None,
            "peak_rss_bytes": 1000, "client_queue_ms": 0,
            "server_queue_ms": None, "unattributed_ms": 10 if status == "success" else None,
            "prompt_tokens_per_second": 200 if status == "success" else None,
            "decode_tokens_per_second": 20 if status == "success" else None}


def test_aggregate_requires_thirty_raw_attempts_and_reports_missing_ttft():
    records = [_row(number) for number in range(29)] + [_row(29, "timeout")]
    summary = summarize_records(records)
    group = summary["groups"][0]
    assert summary["status"] == "MEASURED"
    assert group["counts"] == {"success": 29, "timeout": 1, "failed": 0}
    assert group["ttft_ms"]["observed"] == 29
    assert group["total_latency_ms_all_terminals"]["observed"] == 30
    assert group["server_queue_ms"]["missing"] == 30
    assert summarize_records(records[:-1])["status"] == "INCOMPLETE"
    with pytest.raises(ValueError, match="duplicated"):
        summarize_records(records + [records[0]])


def test_wave_intervals_prove_overlap_and_cold_ci_uses_distinct_processes():
    rows = []
    for wave in range(2):
        for index in range(2):
            row = _row(wave * 2 + index)
            row.update({"phase": "cold", "concurrency": 2,
                        "wave_id": f"cold-wave-{wave}",
                        "wave_expected_concurrency": 2,
                        "server_instance_id": f"server-{wave}",
                        "cold_start_ms": 100 + 50 * wave,
                        "started_monotonic_ns": wave * 1000 + index * 10,
                        "ended_monotonic_ns": wave * 1000 + 100 + index * 10})
            rows.append(row)
    group = summarize_records(rows, minimum_attempts=4)["groups"][0]
    assert group["attempts"] == 4 and group["independent_cold_processes"] == 2
    assert group["cold_start_ms"]["observed"] == 2
    assert group["cold_start_ms"]["p95_ci95"] is not None
    assert group["concurrency_evidence"]["observed_waves"] == 2
    assert group["concurrency_evidence"]["max_in_flight"] == 2
    assert group["concurrency_evidence"]["all_requested_waves_observed"] is True
    rows[1]["started_monotonic_ns"] = rows[0]["ended_monotonic_ns"] + 1
    assert summarize_records(rows, minimum_attempts=4)["groups"][0][
        "concurrency_evidence"]["all_requested_waves_observed"] is False
