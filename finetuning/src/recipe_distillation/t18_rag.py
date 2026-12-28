"""Measure approved T13 local retrieval separately from llama-server generation."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from .rag_index import load_index, query
from .split_pack import alias_map
from .t18_benchmark import _file_sha, _hardware, _rss_hwm, _sha, _workload, _write_jsonl
from .t18_measure import MEASUREMENT_VERSION, summarize_records

RAG_VERSION = "t18-rag-overhead-1.1"


def run_rag(*, index_dir: Path, catalog: Path, workload: Path, queries_file: Path,
            output_root: Path, version: str, trials_per_case: int = 30,
            query_fn=None) -> dict:
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version) or
            type(trials_per_case) is not int or not 1 <= trials_per_case <= 500):
        raise ValueError("invalid T18 RAG benchmark version or trial count")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T18 RAG benchmark version exists")
    cases, workload_sha = _workload(workload)
    query_bytes = queries_file.read_bytes()
    queries = [json.loads(line) for line in query_bytes.splitlines() if line]
    if (len(queries) != len(cases) or
            {item.get("id") for item in queries} != {item["id"] for item in cases} or
            any(set(item) != {"id", "text"} or not isinstance(item["text"], str) or
                not item["text"].strip() for item in queries)):
        raise ValueError("T18 RAG queries do not match the frozen model workload")
    by_id = {item["id"]: item["text"] for item in queries}
    docs, index_config, index_manifest = load_index(index_dir)
    if (index_manifest.get("document_count", 0) < 1 or
            index_manifest.get("purpose") != "experiment" or
            index_manifest.get("experiment_eligible") is not True or
            index_manifest.get("runtime_only") is not False or
            type(index_manifest.get("query_count")) is not int or
            index_manifest["query_count"] < 100 or
            not re.fullmatch(r"[0-9a-f]{64}", str(index_manifest.get(
                "source_review_sha256"))) or
            not re.fullmatch(r"[0-9a-f]{64}", str(index_manifest.get(
                "gold_manifest_sha256")))):
        raise ValueError("T18 RAG requires an eligible reviewed T13 experiment index")
    aliases, catalog_sha = alias_map(catalog)
    if catalog_sha != index_manifest.get("catalog_sha256"):
        raise ValueError("T18 RAG catalog differs from index")
    simulated = query_fn is not None
    query_fn = query if query_fn is None else query_fn
    rows = []
    for case in cases:
        for trial in range(trials_per_case):
            started = time.monotonic_ns()
            response = query_fn(docs, by_id[case["id"]], aliases, index_config)
            ended = time.monotonic_ns()
            elapsed_ms = round((ended - started) / 1e6, 3)
            rows.append({"measurement_version": MEASUREMENT_VERSION,
                         "attempt_id": f"rag-{case['id']}-{trial}", "case_id": case["id"],
                         "phase": "retrieval", "input_bucket": case["input_bucket"],
                         "wave_id": f"rag-{case['id']}-{trial}",
                         "wave_expected_concurrency": 1,
                         "started_monotonic_ns": started, "ended_monotonic_ns": ended,
                         "output_bucket": case["output_bucket"], "concurrency": 1,
                         "threads": 1, "context_tokens": 0, "max_output_tokens": 0,
                         "status": "success", "total_ms": elapsed_ms, "ttft_ms": None,
                         "client_queue_ms": 0, "server_queue_ms": None,
                         "peak_rss_bytes": _rss_hwm(os.getpid()),
                         "result_count": len(response["results"]),
                         "result_ids": [item["document_id"] for item in response["results"]]})
    if (_file_sha(workload) != workload_sha or _file_sha(queries_file) != _sha(query_bytes) or
            load_index(index_dir)[2]["documents_sha256"] != index_manifest["documents_sha256"]):
        raise ValueError("T18 RAG workload, queries or index changed during measurement")
    output_root.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    files = {"raw.jsonl": _write_jsonl(target / "raw.jsonl", rows)}
    report = {"rag_version": RAG_VERSION, "status": "SIMULATED" if simulated else
              "RAG_OVERHEAD_MEASURED", "version": version,
              "measurement_code_sha256": {"measure": _file_sha(Path(__file__).with_name(
                  "t18_measure.py")), "rag": _file_sha(Path(__file__))},
              "workload_sha256": workload_sha, "queries_sha256": _sha(query_bytes),
              "index_documents_sha256": index_manifest["documents_sha256"],
              "catalog_sha256": catalog_sha, "hardware": _hardware(),
              "trials_per_case": trials_per_case,
              "summary": summarize_records(rows), "files": files,
              "generation_included": False}
    (target / "manifest.json").write_text(json.dumps(report, ensure_ascii=False,
        sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return report
