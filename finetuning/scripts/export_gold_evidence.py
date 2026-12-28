"""Export layered T10 evidence as a blank non-authoritative human worksheet."""

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from build_name_catalog import normalize_name
from prepare_gold_candidates import prepare

from recipe_distillation.gold_review import _metric_paths


def protect(value):
    text = str(value)
    normalized = unicodedata.normalize("NFKC", text)
    if re.match(r"^[\s\x00-\x1f\ufeff]*[=+@-]", normalized) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def compact(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def field(output, metric, path):
    i, *rest = map(int, re.findall(r"\[(\d+)\]", path))
    if metric == "continuous_groups":
        group = output["continuous_groups"][i]
        return "连续步骤", compact(group["task_ids"]), group.get("evidence", []), "", ""
    if metric in ("ingredient_entities", "quantity_units"):
        ing = output["ingredients"][i]
        if metric == "ingredient_entities":
            return "食材", ing["name"], ing.get("name_evidence", []), "", ""
        return (
            ing["name"],
            str(ing.get("quantity_raw") or "") + (ing.get("unit") or ""),
            ing.get("quantity_evidence", []),
            ing["quantity_state"],
            ing.get("estimate_reason"),
        )
    step = output["steps"][i]
    if metric == "durations":
        return (
            step["name"],
            step["duration_seconds"],
            step.get("duration_evidence", []),
            step["duration_state"],
            step.get("estimate_reason"),
        )
    dep = step["dependencies"][rest[0]]
    names = {s["local_id"]: s["name"] for s in output["steps"]}
    return (
        step["name"],
        f"{names[dep['before']]} ({dep['before']}) → {step['name']} ({step['local_id']})",
        dep.get("evidence", []),
        "",
        "",
    )


def rows(report):
    versions = defaultdict(set)
    candidates = {}
    for group in report["sources"]:
        source = group["source"]
        for candidate in group["candidates"]:
            label = candidate["payload"]["label"]
            if label["route"] != "layered" or candidate["t09"]["status"] == "label_invalid":
                continue
            output = label["output"]
            version = source["source_id"], source["source_version"]
            versions[normalize_name(output["name"])].add(version)
            digest = hashlib.sha256(compact(output).encode()).hexdigest()
            key = (*version, candidate["task_id"], label["model"], label["model_revision"], digest)
            entry = candidates.setdefault(key, (source, candidate, set()))
            entry[2].add(candidate["database"])
    for key, (source, candidate, dbs) in candidates.items():
        label = candidate["payload"]["label"]
        output = label["output"]
        semantic = candidate["t09"]
        issues = semantic["issues"]
        metrics = _metric_paths(output, "layered")
        missing_edges = len(output["steps"]) > 1 and not metrics["critical_edges"]
        for metric, paths in metrics.items():
            for path in sorted(paths, key=lambda p: tuple(map(int, re.findall(r"\d+", p)))):
                context, value, spans, state, reason = field(output, metric, path)
                spans = spans or []
                for s in spans:
                    if (
                        not 0 <= s["start"] < s["end"] <= len(source["raw_text"])
                        or source["raw_text"][s["start"] : s["end"]] != s["quote"]
                    ):
                        raise ValueError("Unbound evidence")
                yield dict(
                    source_id=key[0],
                    source_version=key[1],
                    family_id=source["family_id"],
                    task_id=key[2],
                    model=key[3],
                    model_revision=key[4],
                    output_sha256=key[5],
                    databases=compact(sorted(dbs)),
                    菜名=output["name"],
                    同名多版本="是" if len(versions[normalize_name(output["name"])]) > 1 else "否",
                    依赖核对="多步骤未标依赖，需核对遗漏" if missing_edges else "",
                    原文链接=source["url"],
                    原文哈希=source["raw_hash"],
                    原文行号从一开始=compact(
                        [source["raw_text"].count("\n", 0, s["start"]) + 1 for s in spans]
                    ),
                    metric=metric,
                    field_path=path,
                    对象=context,
                    候选值="" if value is None else value,
                    候选状态=state,
                    估计原因=reason or "",
                    证据原文=compact([s["quote"] for s in spans]),
                    原文偏移起含止不含=compact([[s["start"], s["end"]] for s in spans]),
                    T09状态=semantic["status"],
                    T09该字段提示=";".join(s["code"] for s in issues if s["field_path"] == path),
                    T09全局提示=compact([[s["field_path"], s["code"]] for s in issues]),
                    人工判断="",
                    备注="",
                )


def export(report, path):
    records = list(rows(report))
    if not records:
        raise ValueError("No reviewable layered fields")
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for record in records:
            writer.writerow({k: protect(v) for k, v in record.items()})
    return len(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True, action="extend", nargs="+")
    for flag in ("clean-file", "t06-manifest", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    print(export(prepare(args.database, args.clean_file, args.t06_manifest), args.output))
