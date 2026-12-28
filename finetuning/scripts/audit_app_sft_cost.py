"""Offline engineering cost reconciliation. Provider invoice and hardware rates are unknown."""

import argparse
import hashlib
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path

from collect_app_sft import BJ, MAX_TOKENS, SYSTEM, URL, charge, payload, peak
from pack_app_sft import compact, sha, unique
from run_app_sft import dataset


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        result = hashlib.sha256()
        for block in iter(lambda: stream.read(1048576), b""):
            result.update(block)
        return result.hexdigest()


def rows(path):
    with path.open(encoding="utf8") as stream:
        for line in stream:
            yield json.loads(line, object_pairs_hook=unique)


def timestamp(raw):
    t = datetime.fromisoformat(raw)
    require(t.tzinfo == BJ, "Expected Beijing timestamp")
    return t


def reconcile(reservations, records, sources):
    pending = {}
    seen = set()
    receipts = {}
    providers = set()
    totals = Counter()
    dates = set()
    for r in reservations:
        src = r["source"]
        sid = src["source_id"]
        body = json.dumps(payload(src["text"]), ensure_ascii=False)
        key = sha(body)
        reserve = ((len(body.encode()) + 512 + 4 * MAX_TOKENS) * 22 + 9) // 10
        require(
            sources.get(sid) == src
            and key == r["request_sha256"]
            and r["endpoint"] == URL
            and r["model"] == "deepseek-flash"
            and r["engineering_only"] is True,
            "Request mismatch",
        )
        require(key not in pending and sid not in seen, "Duplicate reservation")
        require(
            type(r["reserved_micro_cny"]) is int and reserve == r["reserved_micro_cny"],
            "Reservation mismatch",
        )
        seen.add(sid)
        pending[key] = r
        totals["reserved_micro_cny"] += reserve
        dates.add(timestamp(r["started"]).date().isoformat())
    for r in records:
        ref = pending.pop(r["request_sha256"], None)
        require(ref and all(r[k] == v for k, v in ref.items()), "Unmatched or duplicate record")
        start, end = timestamp(r["started"]), timestamp(r["finished"])
        require(start <= end, "Reversed timestamps")
        usage = r["usage"]
        response = r["response"]
        require(
            usage == (response.get("usage") if isinstance(response, dict) else None),
            "Usage mismatch",
        )
        reserve = ref["reserved_micro_cny"]
        cost, known = charge(usage, start, end, reserve)
        require(
            type(r["cost_micro_cny"]) is int
            and r["cost_micro_cny"] == cost
            and r["usage_known"] is known,
            "Cost mismatch",
        )
        if not known:
            require(
                r["accepted"] is False and r["reason"] == "unknown_usage",
                "Unknown billing accepted",
            )
            totals["unknown_calls"] += 1
            totals["unknown_reserved_micro_cny"] += reserve
            continue
        require(
            cost <= reserve
            and type(usage.get("total_tokens")) is int
            and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
            and usage["completion_tokens"] <= MAX_TOKENS,
            "Usage or reserve exceeded",
        )
        provider = response["id"]
        require(
            isinstance(provider, str)
            and provider
            and provider not in providers
            and response["model"] == r["model"],
            "Duplicate or invalid provider",
        )
        providers.add(provider)
        totals["known_micro_cny"] += cost
        totals["peak_calls" if peak(start) or peak(end) else "off_peak_calls"] += 1
        for field in (
            "prompt_tokens",
            "prompt_cache_hit_tokens",
            "prompt_cache_miss_tokens",
            "completion_tokens",
        ):
            totals[field] += usage[field]
        require(
            type(r["accepted"]) is bool and r["accepted"] == (r["reason"] is None),
            "Invalid acceptance",
        )
        totals["collector_accepted"] += int(r["accepted"])
        if r["status"] == 200 and (r["accepted"] or str(r["reason"]).startswith("validation: ")):
            require(response["choices"][0]["message"]["content"] == r["answer"], "Answer mismatch")
            receipts[sha(compact(response))] = r["source"]
    totals["pending_calls"] = len(pending)
    totals["unknown_reserved_micro_cny"] += sum(r["reserved_micro_cny"] for r in pending.values())
    totals["calls"] = len(seen)
    totals["unknown_calls"] += 0
    totals["collection_dates_bj"] = sorted(dates)
    return dict(totals), receipts


def training_cost(directory, manifest):
    first, last = [
        json.loads((directory / name).read_bytes())
        for name in ("metrics-before-recompute.json", "metrics.json")
    ]
    require(
        first["binding"] == last["binding"] and last["binding"]["manifest"] == manifest,
        "Training binding mismatch",
    )
    require(
        first["resumed_from"] == 0
        and first["step"] == last["resumed_from"] == len(first["history"]) == 10
        and last["history"][:10] == first["history"]
        and last["step"] == len(last["history"]) == 250
        and last["status"] == "completed"
        and last["train_count"] == 2000
        and last["validation_count"] == 16
        and [h["step"] for h in last["history"]] == list(range(1, 251)),
        "Broken training history",
    )
    seconds = [m["session_seconds"] for m in (first, last)]
    require(
        all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in seconds),
        "Invalid session duration",
    )
    return dict(
        session_seconds=seconds,
        total_seconds=sum(seconds),
        gpu_hours=sum(seconds) / 3600,
        hardware_cny=None,
    )


def audit(batch, training):
    pack = batch / "pack-v1"
    manifest = pack / "manifest.json"
    m = json.loads(manifest.read_bytes())
    inputs = batch / "inputs.jsonl"
    records = batch / "live/records.jsonl"
    require(
        m["inputs_sha256"] == digest(inputs)
        and m["records_sha256"] == digest(records)
        and m["system_sha256"] == sha(SYSTEM)
        and m["engineering_only"] is True,
        "Manifest mismatch",
    )
    sources = {}
    for source in rows(inputs):
        require(source["source_id"] not in sources, "Duplicate source")
        sources[source["source_id"]] = source
    totals, receipts = reconcile(rows(batch / "live/reservations.jsonl"), rows(records), sources)
    train, val = dataset(pack)
    require(
        len(val) == 16
        and len(train) + len(val) <= m["eligible"] <= len(receipts)
        and m["eligible"] + sum(m["rejected"].values())
        == totals["calls"] - totals["pending_calls"],
        "Count mismatch",
    )
    for item in train + val:
        source = receipts.pop(item["receipt"], None)
        require(
            source
            and all(source[k] == item[k] for k in ("source_id", "group", "name", "source_url"))
            and payload(source["text"])["messages"] == item["messages"][:-1],
            "Receipt mismatch",
        )
    cost = (
        None
        if totals["unknown_calls"] or totals["pending_calls"]
        else totals["known_micro_cny"] / 1e6
    )
    denominators = dict(
        calls=totals["calls"],
        eligible=m["eligible"],
        train=len(train),
        collector_accepted=totals["collector_accepted"],
    )
    return dict(
        scope="app_engineering_only",
        manifest_sha256=digest(manifest),
        ledger=totals,
        rates_cny_per_million=dict(hit=0.02, miss=1, completion=4, peak_multiplier=2),
        estimated_teacher_cny=cost,
        provider_invoice_cny=None,
        counts=denominators,
        estimated_teacher_cny_per={
            k: cost / v if cost is not None and v else None for k, v in denominators.items()
        },
        training=training_cost(training, digest(manifest)),
        human_cny=None,
        fetch_cny=None,
        inference_cny=None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, type=Path)
    parser.add_argument("--training", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.batch, args.training), indent=2, allow_nan=False))
