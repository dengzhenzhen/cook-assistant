"""T18 llama-server SSE measurements and fixed-denominator summaries."""

from __future__ import annotations

import hashlib
import json
import math
import random
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from typing import Any

import httpx

MEASUREMENT_VERSION = "t18-measure-1.1"
GROUP_KEYS = ("phase", "input_bucket", "output_bucket", "concurrency", "threads",
              "context_tokens", "max_output_tokens")


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _number(value: Any) -> float | None:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[math.ceil(fraction * len(ordered)) - 1], 3)


def _wave_ci(rows: list[dict], field: str, fraction: float) -> list[float] | None:
    if not rows or any(not isinstance(row.get("wave_id"), str) or not row["wave_id"]
                       for row in rows):
        return None
    waves: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        value = _number(row.get(field))
        if value is not None:
            waves[row["wave_id"]].append(value)
    clusters = [values for values in waves.values() if values]
    if len(clusters) < 2:
        return None
    rng = random.Random(1801)
    draws = []
    for _ in range(300):
        sampled = [value for _wave in clusters
                   for value in clusters[rng.randrange(len(clusters))]]
        draws.append(_percentile(sampled, fraction))
    return [_percentile(draws, 0.025), _percentile(draws, 0.975)]


class SSEMeasurement:
    """Parse the pinned llama.cpp non-OAI /completion stream without inferring tokens."""

    def __init__(self, request_prompt: str, start_ns: int):
        self.request_prompt = request_prompt
        self.start_ns = start_ns
        self._data: list[str] = []
        self._data_first_ns: int | None = None
        self.events: list[dict] = []
        self.final: dict | None = None
        self.first_content_ns: int | None = None
        self.content_parts: list[str] = []
        self.done = False

    def feed(self, line: str, now_ns: int) -> None:
        if not isinstance(line, str) or now_ns < self.start_ns:
            raise ValueError("invalid T18 stream line or timestamp")
        if line.startswith("data:"):
            if self._data_first_ns is None:
                self._data_first_ns = now_ns
            self._data.append(line[5:].lstrip(" "))
        elif line == "":
            self._flush(now_ns)
        elif line.startswith(":") or line.startswith(("event:", "id:", "retry:")):
            return
        else:
            raise ValueError("unrecognized T18 SSE field")

    def _flush(self, now_ns: int) -> None:
        if not self._data:
            return
        data = "\n".join(self._data)
        self._data.clear()
        first_data_ns = self._data_first_ns
        self._data_first_ns = None
        if data == "[DONE]":
            if self.final is None:
                raise ValueError("T18 stream ended without a final response")
            self.done = True
            return
        if self.final is not None:
            raise ValueError("T18 stream contains data after the final response")
        try:
            body = json.loads(data)
        except json.JSONDecodeError as error:
            raise ValueError("T18 SSE event is not JSON") from error
        if not isinstance(body, dict) or type(body.get("stop")) is not bool:
            raise ValueError("T18 SSE event lacks a stop flag")
        content = body.get("content")
        if not isinstance(content, str):
            raise ValueError("T18 SSE event lacks text content")
        if content and self.first_content_ns is None:
            self.first_content_ns = first_data_ns if first_data_ns is not None else now_ns
        if content:
            self.content_parts.append(content)
        self.events.append({"elapsed_ms": round((now_ns - self.start_ns) / 1e6, 3),
                            "stop": body["stop"], "content_bytes": len(content.encode()),
                            "content_sha256": _sha(content.encode()),
                            "tokens_predicted": body.get("tokens_predicted")})
        if body["stop"]:
            self.final = body

    def result(self, end_ns: int) -> dict:
        self._flush(end_ns)
        body = self.final
        if body is None:
            raise ValueError("T18 SSE stream lacks a final response")
        if body.get("prompt") != self.request_prompt:
            raise ValueError("T18 llama-server processed a different prompt")
        if body.get("truncated") is not False:
            raise ValueError("T18 llama-server truncated the request")
        evaluated, predicted = body.get("tokens_evaluated"), body.get("tokens_predicted")
        if (type(evaluated) is not int or evaluated < 0 or type(predicted) is not int or
                predicted < 0):
            raise ValueError("T18 final token counts are invalid")
        timings = body.get("timings")
        if not isinstance(timings, dict):
            raise ValueError("T18 final response lacks server timings")
        prompt_ms, predicted_ms = _number(timings.get("prompt_ms")), _number(timings.get(
            "predicted_ms"))
        prompt_n, predicted_n = timings.get("prompt_n"), timings.get("predicted_n")
        if (prompt_ms is None or predicted_ms is None or
                type(prompt_n) is not int or prompt_n < 0 or
                type(predicted_n) is not int or predicted_n < 0 or
                predicted_n != predicted):
            raise ValueError("T18 server timings and output tokens disagree")
        total_ms = round((end_ns - self.start_ns) / 1e6, 3)
        return {"status": "success", "total_ms": total_ms,
                "ttft_ms": self.observed_ttft_ms(),
                "first_token_monotonic_ns": self.first_content_ns,
                "ttft_observed": self.first_content_ns is not None,
                "prompt_tokens": evaluated, "output_tokens": predicted,
                "prompt_tokens_per_second": (round(prompt_n * 1000 / prompt_ms, 3)
                                             if prompt_ms > 0 else None),
                "decode_tokens_per_second": (round(predicted_n * 1000 / predicted_ms, 3)
                                             if predicted_ms > 0 else None),
                "server_prompt_ms": prompt_ms, "server_decode_ms": predicted_ms,
                "server_cached_tokens": body.get("tokens_cached"),
                "unattributed_ms": round(max(0, total_ms - prompt_ms - predicted_ms), 3),
                "server_queue_ms": None,
                "stop_type": body.get("stop_type"),
                "response_content_sha256": _sha("".join(self.content_parts).encode()),
                "response_content_bytes": len("".join(self.content_parts).encode()),
                "events": self.events}

    def observed_ttft_ms(self) -> float | None:
        return (round((self.first_content_ns - self.start_ns) / 1e6, 3)
                if self.first_content_ns is not None else None)


def measure_completion(client: httpx.Client, endpoint: str, payload: dict,
                       *, timeout_seconds: float, clock_ns: Callable[[], int] = time.monotonic_ns
                       ) -> dict:
    """Measure one streamed local request; failures remain explicit raw attempts."""
    if (not isinstance(payload.get("prompt"), str) or not payload["prompt"] or
            payload.get("stream") is not True or payload.get("cache_prompt") is not False or
            type(timeout_seconds) not in (int, float) or not math.isfinite(timeout_seconds) or
            timeout_seconds <= 0):
        raise ValueError("T18 needs a nonempty deterministic streaming request")
    started_at = datetime.now(timezone.utc).isoformat()
    start = clock_ns()
    deadline = start + int(timeout_seconds * 1e9)
    collector = SSEMeasurement(payload["prompt"], start)
    status = None
    try:
        with client.stream("POST", endpoint.rstrip("/") + "/completion", json=payload,
                           timeout=timeout_seconds) as response:
            status = response.status_code
            response.raise_for_status()
            for line in response.iter_lines():
                now = clock_ns()
                if now >= deadline:
                    raise TimeoutError("T18 whole-request deadline exceeded during SSE")
                collector.feed(line, now)
        ended = clock_ns()
        if ended >= deadline:
            raise TimeoutError("T18 whole-request deadline exceeded after SSE")
        result = collector.result(ended)
    except TimeoutError:
        ended = clock_ns()
        result = {"status": "timeout", "error_code": "whole_request_deadline_exceeded",
                  "total_ms": round((ended - start) / 1e6, 3),
                  "ttft_ms": collector.observed_ttft_ms(),
                  "first_token_monotonic_ns": collector.first_content_ns,
                  "events": collector.events}
    except httpx.TimeoutException:
        ended = clock_ns()
        result = {"status": "timeout", "error_code": "deadline_exceeded",
                  "total_ms": round((ended - start) / 1e6, 3),
                  "ttft_ms": collector.observed_ttft_ms(),
                  "first_token_monotonic_ns": collector.first_content_ns,
                  "events": collector.events}
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
        ended = clock_ns()
        result = {"status": "failed", "error_code": "stream_or_response_invalid",
                  "error_detail": str(error)[:300],
                  "total_ms": round((ended - start) / 1e6, 3),
                  "ttft_ms": collector.observed_ttft_ms(),
                  "first_token_monotonic_ns": collector.first_content_ns,
                  "events": collector.events}
    return {"measurement_version": MEASUREMENT_VERSION,
            "started_at": started_at, "started_monotonic_ns": start,
            "ended_monotonic_ns": ended,
            "request": payload, "http_status": status,
            "timeout_policy": "whole-request elapsed check plus httpx idle read; production wave watchdog is hard",
            **result}


def _metric(rows: list[dict], field: str) -> dict:
    known = [_number(row.get(field)) for row in rows]
    values = [value for value in known if value is not None]
    return {"observed": len(values), "missing": len(rows) - len(values),
            "p50": _percentile(values, 0.5), "p95": _percentile(values, 0.95),
            "p50_ci95": _wave_ci(rows, field, 0.5),
            "p95_ci95": _wave_ci(rows, field, 0.95)}


def _overlap(rows: list[dict]) -> dict:
    waves: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if isinstance(row.get("wave_id"), str) and row["wave_id"]:
            waves[row["wave_id"]].append(row)
    observed = []
    missing = 0
    for wave_id, current in sorted(waves.items()):
        if any(type(item.get("started_monotonic_ns")) is not int or
               type(item.get("ended_monotonic_ns")) is not int or
               item["ended_monotonic_ns"] < item["started_monotonic_ns"] or
               type(item.get("wave_expected_concurrency")) is not int
               for item in current):
            missing += 1
            continue
        points = sorted((stamp, delta) for item in current for stamp, delta in (
            (item["started_monotonic_ns"], 1), (item["ended_monotonic_ns"], -1)))
        active = peak = 0
        for _, delta in points:
            active += delta
            peak = max(peak, active)
        expected = max(item["wave_expected_concurrency"] for item in current)
        observed.append({"wave_id": wave_id, "max_in_flight": peak,
                         "expected_concurrency": expected,
                         "requested_overlap_observed": peak >= expected})
    return {"observed_waves": len(observed), "missing_waves": missing,
            "max_in_flight": max((item["max_in_flight"] for item in observed), default=None),
            "all_requested_waves_observed": (all(item["requested_overlap_observed"]
                                                for item in observed) if observed and
                                                missing == 0 else None),
            "waves": observed}


def summarize_records(rows: Iterable[dict], *, minimum_attempts: int = 30) -> dict:
    """Group by workload and settings; require complete planned attempts per cell."""
    if type(minimum_attempts) is not int or minimum_attempts < 1:
        raise ValueError("T18 minimum attempts must be positive")
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    ids: set[str] = set()
    for row in rows:
        if (row.get("measurement_version") != MEASUREMENT_VERSION or
                row.get("status") not in {"success", "timeout", "failed"} or
                any(key not in row for key in GROUP_KEYS) or
                not isinstance(row.get("attempt_id"), str) or not row["attempt_id"] or
                row["attempt_id"] in ids):
            raise ValueError("invalid or duplicated T18 raw attempt")
        ids.add(row["attempt_id"])
        grouped[tuple(row[key] for key in GROUP_KEYS)].append(row)
    groups = []
    for key, current in sorted(grouped.items()):
        successes = [row for row in current if row["status"] == "success"]
        cold_by_process = {row["server_instance_id"]: row for row in current
                           if row["phase"] == "cold" and isinstance(
                               row.get("server_instance_id"), str)}
        counts = {status: sum(row["status"] == status for row in current)
                  for status in ("success", "timeout", "failed")}
        groups.append({"key": dict(zip(GROUP_KEYS, key, strict=True)),
                       "attempts": len(current), "counts": counts,
                       "coverage": "COMPLETE" if len(current) >= minimum_attempts else
                                   "INSUFFICIENT_ATTEMPTS",
                       "total_latency_ms_all_terminals": _metric(current, "total_ms"),
                       "cold_start_ms": _metric(list(cold_by_process.values()), "cold_start_ms"),
                       "independent_cold_processes": len(cold_by_process),
                       "concurrency_evidence": _overlap(current),
                       "ttft_ms": _metric(current, "ttft_ms"),
                       "prompt_tokens_per_second": _metric(successes,
                                                           "prompt_tokens_per_second"),
                       "decode_tokens_per_second": _metric(successes,
                                                           "decode_tokens_per_second"),
                       "peak_rss_bytes": _metric(current, "peak_rss_bytes"),
                       "client_queue_ms": _metric(current, "client_queue_ms"),
                       "server_queue_ms": _metric(current, "server_queue_ms"),
                       "unattributed_ms": _metric(successes, "unattributed_ms")})
    return {"measurement_version": MEASUREMENT_VERSION,
            "status": "INCOMPLETE" if not groups or any(group["coverage"] != "COMPLETE"
                                                   for group in groups) else "MEASURED",
            "minimum_attempts_per_group": minimum_attempts,
            "total_attempts": len(ids), "groups": groups,
            "latency_percentile_method": "nearest_rank",
            "confidence_interval_method": "deterministic wave-cluster bootstrap, 300 resamples; N/A without wave IDs",
            "server_queue_note": "N/A unless server exposes queue time; unattributed includes HTTP and queue"}
