"""Summarize the 48-recipe local engineering replay without inference or raw recipe content."""

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

from benchmark_app_gguf import read_prompts
from replay_app_schedule import RULE_VERSION, indexed, replay
from score_app_action_coverage import score
from service.completion_json import strict_completion_json

from recipe_distillation.t18_benchmark import _file_sha, _sha
from recipe_distillation.t18_measure import _percentile

ORDER_SHA = "7a371e6c1d665481f55d10252963d8e09d5c6908dd5d3394a1c9f74032e83cc3"
CPU = ("f16", "q8_0", "q5_k_m", "q4_k_m")
GROUPS = {"old16": range(1, 17), "new32": range(17, 49),
          "independent31": [i for i in range(17, 49) if i != 41], "all48": range(1, 49)}
FLAGS = ("strict_json", "parsed", "scheduled", "complete", "task_text_complete")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def distribution(values):
    observed = [x for x in values if x is not None]
    require(all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in observed), "Invalid metric")
    return dict(observed=len(observed), missing=len(values)-len(observed),
                p50=_percentile(observed, .50), p95=_percentile(observed, .95))


def cpu_metrics(cpu, stage, prompts, prompt_hash, answers, prediction_hash):
    folder = cpu / stage
    report = strict_completion_json((folder / "report.json").read_bytes())
    binding = report["binding"]
    expected = dict(scope="engineering_only", model_sha256=_file_sha(cpu / (stage + ".gguf")),
                    prompts_sha256=prompt_hash, parallel=1, limit_tokens=2048, context_per_slot=4096,
                    gpu_layers=0, cache_prompt=False, cache_ram=0, temperature=0, seed=17, warmup=False)
    require(all(binding[k] == v and type(binding[k]) is type(v) for k, v in expected.items())
            and re.fullmatch("[0-9a-f]{64}", binding["server_sha256"])
            and type(binding["threads"]) is int and binding["threads"] > 0, "CPU binding mismatch")
    timings, digest = indexed(folder / "timings.jsonl")
    require(list(timings) == list(answers) and report["count"] == len(answers)
            and digest == report["timings_sha256"] and prediction_hash == report["predictions_sha256"],
            "CPU output or timing mismatch")
    sessions = report["sessions"]
    starts = [s["start_row"] for s in sessions]
    require(starts and starts[0] == 1 and starts == sorted(set(starts)) and starts[-1] <= len(answers),
            "Invalid session starts")
    peaks = []
    for n, (key, t) in enumerate(timings.items(), 1):
        session = sum(i <= n for i in starts)
        peak = t["vm_hwm_bytes"]
        require(t["status"] == "success" and t["session"] == session and t["wave"] == n
                and type(peak) is int and 0 < peak <= sessions[session-1]["vm_hwm_bytes"]
                and (n in starts or peak >= peaks[-1])
                and t["prompt_tokens"] == len(prompts[n-1]["token_ids"])
                and t["response_content_sha256"] == _sha(answers[key]["prediction"].encode())
                and t["total_ms"] == round((t["ended_monotonic_ns"] - t["started_monotonic_ns"]) / 1e6, 3)
                and (t["ttft_ms"] is None or 0 <= t["ttft_ms"] <= t["total_ms"]),
                "Inconsistent CPU timing")
        peaks.append(peak)
    require(max(peaks) == report["vm_hwm_bytes"]
            and [peaks[end-2] for end in starts[1:] + [len(peaks)+1]] == [s["vm_hwm_bytes"] for s in sessions],
            "VmHWM mismatch")
    meta = dict(model_sha256=expected["model_sha256"], model_bytes=(cpu / (stage + ".gguf")).stat().st_size,
                server_sha256=binding["server_sha256"], threads=binding["threads"], timings_sha256=digest,
                cold_start_ms=distribution([s["cold_start_ms"] for s in sessions]),
                vm_hwm_bytes=max(peaks), report_sha256=_file_sha(folder / "report.json"))
    return list(timings.values()), meta


def evaluate(validation, actions, path, keys, timings):
    coverage = score(actions, validation, path)
    schedule = replay(validation, path)
    require(schedule["predictions_sha256"] == coverage["sha256"]["predictions"]
            and schedule["validation_sha256"] == coverage["sha256"]["validation"], "Inputs changed")
    rows = []
    for n, (key, a, s, t) in enumerate(zip(keys, coverage["rows"], schedule["rows"], timings, strict=True), 1):
        parsed = a["status"] == "parsed"
        require(key == a["receipt"] == s["receipt"] == t["receipt"]
                and (s["status"] not in ("invalid_json", "failed_parse") if parsed else s["status"] == a["status"])
                and type(t["output_tokens"]) is int and 0 <= t["output_tokens"] <= 2048, "Stage row mismatch")
        rows.append(dict(line=n, receipt=key, strict_json=a["status"] != "invalid_json", parsed=parsed,
                         scheduled=s["status"] == "scheduled", schedule_status=s["status"],
                         review_codes=[r["code"] for r in s.get("reasons", [])],
                         complete=not a["missing"], task_text_complete=not a["task_text_missing"],
                         total=a["total"], missing=a["missing"], task_text_missing=a["task_text_missing"],
                         output_tokens=t["output_tokens"]))
    return rows, coverage["sha256"]


def summarize(rows, timings, indices):
    selected = [rows[i-1] for i in indices]
    counts = {flag: sum(r[flag] for r in selected) for flag in FLAGS}
    actions = sum(r["total"] for r in selected)
    result = dict(count=len(selected), passed=counts, rates={k: v/len(selected) for k, v in counts.items()},
                  schedule_status=dict(Counter(r["schedule_status"] for r in selected)),
                  output_tokens=distribution([r["output_tokens"] for r in selected]))
    for label, field in (("primary", "missing"), ("task_text", "task_text_missing")):
        covered = actions - sum(len(r[field]) for r in selected)
        result[label] = dict(actions=actions, covered=covered, micro_coverage=covered/actions)
    if timings:
        values = [timings[i-1] for i in indices]
        for field in ("ttft_ms", "total_ms", "decode_tokens_per_second"):
            result[field] = distribution([v[field] for v in values])
        result["process_hwm_bytes"] = max(v["vm_hwm_bytes"] for v in values)
    return result


def pair(rows, baseline, hashes, f16_hashes):
    for row, base, digest, other in zip(rows, baseline, hashes, f16_hashes, strict=True):
        require(row["receipt"] == base["receipt"] and row["total"] == base["total"], "Pairing mismatch")
        result = {k: int(row[k])-int(base[k]) for k in FLAGS}
        result.update(text_equal=digest == other, action_delta=len(base["missing"])-len(row["missing"]),
                      regained=sorted(set(base["missing"])-set(row["missing"])),
                      lost=sorted(set(row["missing"])-set(base["missing"])))
        row["vs_f16"] = result
    groups = {}
    for group, indices in GROUPS.items():
        comparisons = [rows[i-1]["vs_f16"] for i in indices]
        groups[group] = {"text_equal": sum(r["text_equal"] for r in comparisons)}
        for key in (*FLAGS, "action_delta"):
            values = [r[key] for r in comparisons]
            groups[group][key] = dict(wins=sum(v > 0 for v in values), losses=sum(v < 0 for v in values),
                                      ties=values.count(0))
    return groups


def report(data, hf, cpu, *, cpu_only=False):
    validation, actions = data / "all.jsonl", data / "all-actions.json"
    refs, source_sha = indexed(validation)
    keys = list(refs)
    require(len(keys) == 48 and _sha("\n".join(keys).encode()) == ORDER_SHA, "Unexpected cohort order")
    action_sha = _file_sha(actions)
    meta = strict_completion_json((hf / "report.json").read_bytes())
    prompts = read_prompts(hf / "prompts.jsonl", 2048)
    prompt_sha = _file_sha(hf / "prompts.jsonl")
    require(all(all(m["content"].strip() in p["prompt"] for m in refs[p["receipt"]]["messages"][:2])
                for p in prompts), "HF prompt content mismatch")
    require([p["receipt"] for p in prompts] == keys and meta["count"] == 48
            and meta["validation_sha256"] == source_sha and meta["files"]["prompts.jsonl"] == prompt_sha
            and meta["batch_size"] == 4 and meta["do_sample"] is False and meta["num_beams"] == 1
            and meta["max_new_tokens"] == 2048 and meta["context"] == 4096, "HF binding mismatch")
    stages, texts = {}, {}
    require(len({p["receipt"] for p in prompts}) == 48, "Duplicate prompts")
    for stage in (CPU if cpu_only else ("adapter", "merged", *CPU)):
        path = cpu / stage / "predictions.jsonl" if stage in CPU else hf / (stage + ".jsonl")
        answers, digest = indexed(path)
        require(list(answers) == keys, "Stage receipt order mismatch")
        texts[stage] = [_sha(r["prediction"].encode()) for r in answers.values()]
        if stage in CPU:
            timings, info = cpu_metrics(cpu, stage, prompts, prompt_sha, answers, digest)
        else:
            require(meta["files"][path.name] == digest, "HF predictions mismatch")
            timings, info = meta[stage], {}
        rows, hashes = evaluate(validation, actions, path, keys, timings)
        require(hashes == dict(validation=source_sha, reference=action_sha, predictions=digest), "Input changed")
        groups = {k: summarize(rows, timings if stage in CPU else None, v) for k, v in GROUPS.items()}
        stages[stage] = dict(predictions_sha256=digest, rows=rows, groups=groups, **info)
    require(len({(stages[k]["server_sha256"], stages[k]["threads"]) for k in CPU}) == 1,
            "Different CPU protocols")
    require(len({stages[k]["model_sha256"] for k in CPU}) == len(CPU), "Duplicate quantization files")
    for stage, result in stages.items():
        result["paired_vs_f16"] = pair(result["rows"], stages["f16"]["rows"], texts[stage], texts["f16"])
    return dict(scope="offline_engineering_schedule_handler_only", gold_eligible=False, rule_version=RULE_VERSION,
                percentile="nearest_rank", index_base=1, excluded_new_line=25, stages=stages,
                validation_sha256=source_sha, actions_sha256=action_sha, prompts_sha256=prompt_sha,
                hf_report_sha256=_file_sha(hf / "report.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data", "hf", "cpu", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--cpu-only", action="store_true", help="Reuse HF prompts only, excluding HF predictions")
    args = parser.parse_args()
    result = report(args.data, args.hf, args.cpu, cpu_only=args.cpu_only)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
