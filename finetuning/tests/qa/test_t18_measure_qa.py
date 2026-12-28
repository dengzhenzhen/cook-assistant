"""Independent local SSE measurement probes; no target CPU benchmark."""

import hashlib
import json

import httpx
import pytest

from recipe_distillation.t18_measure import (
    MEASUREMENT_VERSION,
    SSEMeasurement,
    measure_completion,
    summarize_records,
)

PROMPT = "<|im_start|>user\n自编菜<|im_end|>\n<|im_start|>assistant\n"


def _event(body):
    return "data: " + json.dumps(body, ensure_ascii=False)


def _final(content=""):
    return {"stop": True, "content": content, "prompt": PROMPT, "truncated": False,
            "stop_type": "eos", "tokens_evaluated": 12, "tokens_predicted": 1,
            "timings": {"prompt_n": 12, "prompt_ms": 20,
                        "predicted_n": 1, "predicted_ms": 10}}


def test_complete_mock_stream_records_first_nonempty_chunk_and_terminal_counts():
    stream = "\n".join((_event({"stop": False, "content": "好"}), "",
                        _event(_final()), "", "data: [DONE]", "", ""))
    ticks = iter(range(0, 1_000_000_000, 10_000_000))
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, text=stream)), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:12345", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=2, clock_ns=lambda: next(ticks))
    assert row["status"] == "success"
    assert row["ttft_observed"] is True and row["ttft_ms"] is not None
    assert row["prompt_tokens"] == 12 and row["output_tokens"] == 1
    assert row["server_queue_ms"] is None and row["http_status"] == 200
    assert len(row["events"]) == 2


def test_final_only_nonempty_content_records_observed_ttft():
    collector = SSEMeasurement(PROMPT, 0)
    collector.feed(_event(_final(content="好")), 50_000_000)
    collector.feed("", 50_000_000)
    result = collector.result(60_000_000)
    assert result["ttft_observed"] is True
    assert result["ttft_ms"] == 50


def test_timeout_after_content_keeps_observed_ttft():
    class PartialThenTimeout(httpx.SyncByteStream):
        def __iter__(self):
            yield (_event({"stop": False, "content": "好"}) + "\n\n").encode()
            raise httpx.ReadTimeout("self-authored partial timeout")

    ticks = iter(range(0, 1_000_000_000, 10_000_000))
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, stream=PartialThenTimeout())), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:12345", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=2, clock_ns=lambda: next(ticks))
    assert row["status"] == "timeout" and row["http_status"] == 200
    assert row["ttft_ms"] is not None and row["ttft_ms"] >= 0
    assert len(row["events"]) == 1


@pytest.mark.parametrize("terminal", (None, {"truncated": True},
                                      {"tokens_predicted": 2}))
def test_missing_or_invalid_final_frame_is_failed_attempt(terminal):
    chunks = [_event({"stop": False, "content": "好"}), ""]
    if terminal is not None:
        chunks.extend((_event({**_final(), **terminal}), ""))
    stream = "\n".join((*chunks, ""))
    ticks = iter(range(0, 1_000_000_000, 10_000_000))
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, text=stream)), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:12345", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=2, clock_ns=lambda: next(ticks))
    assert row["status"] == "failed"
    assert row["http_status"] == 200
    assert row["ttft_ms"] == 10.0  # observed content remains evidence on a failed attempt
    assert len(row["events"]) >= 1


def test_streamed_output_digest_covers_generated_chunks():
    collector = SSEMeasurement(PROMPT, 0)
    collector.feed(_event({"stop": False, "content": "青"}), 10_000_000)
    collector.feed("", 10_000_000)
    collector.feed(_event({"stop": False, "content": "柠"}), 20_000_000)
    collector.feed("", 20_000_000)
    collector.feed(_event(_final(content="")), 30_000_000)
    collector.feed("", 30_000_000)
    result = collector.result(40_000_000)
    assert result["response_content_sha256"] == hashlib.sha256("青柠".encode()).hexdigest()
    assert result["response_content_bytes"] == len("青柠".encode())


def test_stream_with_frequent_chunks_cannot_exceed_total_deadline():
    stream = "\n".join((_event({"stop": False, "content": "好"}), "",
                        _event(_final()), "", ""))
    ticks = iter(range(0, 2_000_000_000, 100_000_000))
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, text=stream)), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:12345", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=0.1, clock_ns=lambda: next(ticks))
    assert row["status"] == "timeout"
    assert row["error_code"] == "whole_request_deadline_exceeded"
    assert row["total_ms"] >= 100


def test_whole_deadline_before_first_content_keeps_ttft_unknown():
    stream = "\n".join((_event({"stop": False, "content": "迟到"}), "",
                        _event(_final()), "", ""))
    ticks = iter((0, 100_000_000, 110_000_000, 120_000_000))
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, text=stream)), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:12345", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=0.05, clock_ns=lambda: next(ticks))
    assert row["status"] == "timeout" and row["ttft_ms"] is None
    assert row["events"] == [] and row["error_code"] == "whole_request_deadline_exceeded"


def test_whole_deadline_after_first_content_keeps_observed_ttft():
    stream = "\n".join((_event({"stop": False, "content": "先到"}), "",
                        _event({"stop": False, "content": "后到"}), "",
                        _event(_final()), "", ""))
    ticks = iter((0, 10_000_000, 20_000_000, 120_000_000, 130_000_000))
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, text=stream)), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:12345", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=0.1, clock_ns=lambda: next(ticks))
    assert row["status"] == "timeout" and row["ttft_ms"] == 10
    assert len(row["events"]) == 1
    assert row["error_code"] == "whole_request_deadline_exceeded"


def test_stream_exception_after_content_keeps_failed_attempt_and_ttft():
    class BrokenStream(httpx.SyncByteStream):
        def __iter__(self):
            yield (_event({"stop": False, "content": "先到"}) + "\n\n").encode()
            raise httpx.ReadError("self-authored broken stream")

    ticks = iter(range(0, 1_000_000_000, 10_000_000))
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, stream=BrokenStream())), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:12345", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=1, clock_ns=lambda: next(ticks))
    assert row["status"] == "failed" and row["error_code"] == "stream_or_response_invalid"
    assert row["ttft_ms"] == 10 and len(row["events"]) == 1
    assert row["ended_monotonic_ns"] >= row["started_monotonic_ns"]


def test_unterminated_byte_trickle_needs_production_watchdog_for_hard_cutoff():
    class BytesWithoutLine(httpx.SyncByteStream):
        chunks_read = 0

        def __iter__(self):
            for _ in range(20):
                self.chunks_read += 1
                yield b"x"

    stream = BytesWithoutLine()
    ticks = iter((0, 1_000_000_000, 1_100_000_000))
    with httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(
            200, stream=stream)), trust_env=False) as client:
        row = measure_completion(client, "http://127.0.0.1:12345", {
            "prompt": PROMPT, "stream": True, "cache_prompt": False},
            timeout_seconds=0.1, clock_ns=lambda: next(ticks))
    assert row["status"] == "timeout" and row["error_code"] == "whole_request_deadline_exceeded"
    assert stream.chunks_read == 20  # no complete line arrived for the cooperative check
    assert row["total_ms"] > 100


def test_aggregate_counts_failed_attempts_and_keeps_unknown_timing_explicit():
    rows = []
    for index in range(30):
        status = "success" if index < 27 else "timeout" if index < 29 else "failed"
        rows.append({"measurement_version": MEASUREMENT_VERSION,
                     "attempt_id": f"self-authored-{index}", "phase": "warm",
                     "wave_id": f"self-authored-wave-{index // 2}",
                     "wave_expected_concurrency": 2,
                     "input_bucket": "short", "output_bucket": "short", "concurrency": 2,
                     "threads": 4, "context_tokens": 512, "max_output_tokens": 32,
                     "status": status, "total_ms": 100 + index,
                     "ttft_ms": 20 + index if status == "success" else None})
    rows[28]["ttft_ms"] = 12.0  # first token observed before this timeout
    group = summarize_records(rows)["groups"][0]
    assert group["attempts"] == 30 and group["coverage"] == "COMPLETE"
    assert group["counts"] == {"success": 27, "timeout": 2, "failed": 1}
    assert group["total_latency_ms_all_terminals"]["observed"] == 30
    assert {key: group["ttft_ms"][key] for key in ("observed", "missing", "p50", "p95")} == {
        "observed": 28, "missing": 2, "p50": 32.0, "p95": 45.0}
    assert len(group["ttft_ms"]["p50_ci95"]) == len(group["ttft_ms"]["p95_ci95"]) == 2
    assert summarize_records(rows[:-1])["status"] == "INCOMPLETE"
