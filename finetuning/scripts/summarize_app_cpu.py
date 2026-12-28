"""Paired engineering sensitivity intervals and real Q4 concurrency probes."""

import argparse
import hashlib
import json
import random
from pathlib import Path
from statistics import median


def sha(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def sensitivity(left, right, indices, repetitions=10000):
    # Resample whole recipes in pairs so all actions in a recipe stay together.
    pairs = []
    for i in indices:
        a, b = left[i], right[i]
        if a["receipt"] != b["receipt"] or a["total"] != b["total"] or not a["total"]:
            raise ValueError("Different paired references")
        pairs.append((len(a["missing"]) - len(b["missing"]), a["total"]))
    if not pairs:
        raise ValueError("No paired recipes")
    rng = random.Random(20261224)

    def delta(values):
        return round(100 * sum(x for x, _ in values) / sum(n for _, n in values), 4)

    values = sorted(delta(rng.choices(pairs, k=len(pairs))) for _ in range(repetitions))
    return dict(
        count=len(pairs),
        delta_pp=delta(pairs),
        paired_bootstrap_pp=[
            values[int(repetitions * 0.025)],
            values[int(repetitions * 0.975) - 1],
        ],
    )


def probe(root, parallel, stage, keys):
    directory = root / f"q4-parallel-{parallel}"
    report = json.loads((directory / "report.json").read_bytes())
    b = report["binding"]
    path = directory / "timings.jsonl"
    if not (
        b["threads"] == 2
        and b["parallel"] == parallel
        and b["gpu_layers"] == 0
        and b["limit_tokens"] == 64
        and b["model_sha256"] == stage["model_sha256"]
        and b["server_sha256"] == stage["server_sha256"]
        and b["prompts_sha256"] == sha(root / "concurrency-prompts.jsonl")
        and report["timings_sha256"] == sha(path)
        and report["count"] == len(keys) == 32
    ):
        raise ValueError("Different probe settings")
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    if [r["receipt"] for r in rows] != keys or not all(
        r["status"] == "success" and r["output_tokens"] == 64 for r in rows
    ):
        raise ValueError("Incomplete probe")
    waves = [rows[i : i + parallel] for i in range(0, len(rows), parallel)]
    overlap = sum(
        max(r["started_monotonic_ns"] for r in wave) < min(r["ended_monotonic_ns"] for r in wave)
        for wave in waves
    )
    elapsed = (
        sum(
            max(r["ended_monotonic_ns"] for r in wave)
            - min(r["started_monotonic_ns"] for r in wave)
            for wave in waves
        )
        / 1e9
    )
    return dict(
        parallel=parallel,
        requests=len(rows),
        waves=len(waves),
        waves_all_active=overlap,
        vm_hwm_bytes=report["vm_hwm_bytes"],
        median_ttft_ms=median(r["ttft_ms"] for r in rows),
        median_total_ms=median(r["total_ms"] for r in rows),
        aggregate_output_tokens_per_second_including_prefill=64 * len(rows) / elapsed,
        timings_sha256=report["timings_sha256"],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("report", "cpu", "server", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.report.read_bytes())
    stages = data["stages"]
    server = sha(args.server)
    for stage in ["f16", "q8_0", "q5_k_m", "q4_k_m"]:
        if stages[stage]["server_sha256"] != server or stages[stage]["threads"] != 2:
            raise ValueError("Different CPU server")
    groups = {"all48": range(48), "independent31": [i for i in range(16, 48) if i != 40]}
    deltas = {
        stage: {
            g: sensitivity(stages["f16"]["rows"], stages[stage]["rows"], ids)
            for g, ids in groups.items()
        }
        for stage in ("q8_0", "q5_k_m", "q4_k_m")
    }
    q4 = stages["q4_k_m"]
    keys = [r["receipt"] for r in q4["rows"][16:]]
    result = dict(
        scope="engineering_only",
        source_sha256=sha(args.report),
        server_sha256=server,
        seed=20261224,
        resamples=10000,
        action_delta_from_f16=deltas,
        q4_64_tokens=[probe(args.cpu, p, q4, keys) for p in (1, 2, 4)],
    )
    with args.output.open("x") as out:
        json.dump(result, out, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
