"""Audit a T10 worksheet. No signatures, Gold labels, or training approvals are created."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from pathlib import Path

from export_gold_evidence import protect, rows
from prepare_gold_candidates import prepare

IDENTITY = (
    "source_id",
    "source_version",
    "task_id",
    "model",
    "model_revision",
    "output_sha256",
    "metric",
    "field_path",
)
DECISIONS = ("正确", "需修改", "不确定", "")


def identity(row):
    return tuple(row[key] for key in IDENTITY)


def audit(report, worksheet):
    expected = {}
    for original in rows(report):
        row = {k: protect(v) for k, v in original.items()}
        key = identity(row)
        if key in expected:
            raise ValueError("Ambiguous reference identity")
        expected[key] = row
    if not expected:
        raise ValueError("No reviewable fields")
    header = list(next(iter(expected.values())))
    raw = worksheet.read_bytes()
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if next(reader, None) != header:
        raise ValueError("Unexpected worksheet header")
    seen = set()
    records = []
    counts = Counter()
    issues = Counter()
    for line, values in enumerate(reader, 2):
        if len(values) != len(header):
            raise ValueError(f"Wrong column count at record {line}")
        row = dict(zip(header, values, strict=True))
        key = identity(row)
        if key in seen:
            raise ValueError(f"Duplicate record {line}")
        seen.add(key)
        if key not in expected or any(
            row[k] != expected[key][k] for k in header if k not in ("人工判断", "备注")
        ):
            raise ValueError(f"Changed read-only content at record {line}")
        decision = row["人工判断"]
        note = row["备注"]
        if decision not in DECISIONS:
            raise ValueError(f"Invalid decision at record {line}")
        flags = []
        if not decision:
            flags.append("blank")
        if decision in ("需修改", "不确定"):
            flags.append("disputed")
            if not note.strip():
                flags.append("missing_dispute_note")
        if (
            row["T09状态"] != "semantic_pass"
            or row["T09该字段提示"]
            or json.loads(row["T09全局提示"])
        ):
            flags.append("t09_unresolved")
        if row["依赖核对"]:
            flags.append("check_missing_edges")
        if row["同名多版本"] == "是":
            flags.append("check_versions")
        counts[decision or "空白"] += 1
        issues.update(flags)
        records.append(dict(record=line, **row, issues=flags))
    if seen != expected.keys():
        raise ValueError(f"Missing {len(expected) - len(seen)} worksheet records")
    return dict(
        scope="worksheet_audit_only",
        gold_eligible=False,
        signed=False,
        training_eligible=False,
        worksheet_sha256=hashlib.sha256(raw).hexdigest(),
        t06_manifest_sha256=report["t06_manifest_sha256"],
        count=len(records),
        decisions=dict(counts),
        issues=dict(issues),
        records=records,
    )


def write(result, path):
    with path.open("x", encoding="utf8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True, action="extend", nargs="+")
    for flag in ("clean-file", "t06-manifest", "worksheet", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    result = audit(prepare(args.database, args.clean_file, args.t06_manifest), args.worksheet)
    write(result, args.output)
    print(json.dumps({k: v for k, v in result.items() if k != "records"}, ensure_ascii=False))
