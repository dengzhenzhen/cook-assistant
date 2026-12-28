"""T06 conservative cleaning, deterministic duplicate clusters and review queue."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .data_store import DataStore
from .ttdares_cleaning import is_inspected_document
from .ttdares_cleaning import quarantine_reason as ttdares_quarantine_reason
from .wikibooks_cleaning import is_fixed_revision
from .wikibooks_cleaning import quarantine_reason as wiki_quarantine_reason

CLEAN_VERSION = "t06-1.2"
NEAR_THRESHOLD = 0.88  # Provisional until 100 pairs receive human review.
FOOTER = "如果您遵循本指南的制作流程而发现有问题或可以改进的流程，请提出 Issue 或 Pull request 。"
IMAGE_LINE = re.compile(r"^\s*!\[[^\]]*\]\([^)]*\)\s*$")
H1 = re.compile(r"(?m)^#\s+\S")
STEP_HEADING = re.compile(r"(?m)^#{1,4}\s*(?:操作|做法|步骤)\s*$")
INGREDIENT_HEADING = re.compile(r"(?m)^#{1,4}\s*[^\n]*(?:食材|原料|材料|用料)[^\n]*$")
TOP_INGREDIENT_HEADING = re.compile(r"(?m)^##(?!#)\s+[^\n]*(?:食材|原料|材料|用料)[^\n]*$")
TOP_STEP_HEADING = re.compile(r"(?m)^##(?!#)\s+(?:操作|做法|步骤)\s*$")
NUMBERED_STEP = re.compile(r"(?m)^[ \t]*\d+[.、)][ \t]+\S")
QUANTITY = re.compile(r"\d+(?:\.\d+)?\s*(?:g|kg|ml|分钟|小时|秒|克|斤|两|个|勺|毫升|升)", re.I)


def clean_text(raw: str) -> str:
    """Only remove known footer and standalone image references; keep cooking lines verbatim."""
    lines = raw.replace("\r\n", "\n").split("\n")
    kept = [line for line in lines if line.strip() != FOOTER and not IMAGE_LINE.fullmatch(line)]
    return "\n".join(kept).strip() + "\n"


def quarantine_reason(raw: str, clean: str, source_url: str | None = None) -> str | None:
    if len(clean.strip()) < 80:
        return "short_body"
    if is_fixed_revision(source_url):
        reason = wiki_quarantine_reason(clean)
        if reason:
            return reason
        if not any(char.isdigit() for char in clean):
            return "missing_quantities_and_steps"
        recipe_lines = "\n".join(line for line in raw.splitlines()
                                 if not IMAGE_LINE.fullmatch(line))
        if not set(QUANTITY.findall(recipe_lines)).issubset(set(QUANTITY.findall(clean))):
            return "quantity_loss"
        return None
    if is_inspected_document(source_url):
        reason = ttdares_quarantine_reason(clean)
        if reason:
            return reason
        if not any(char.isdigit() for char in clean):
            return "missing_quantities_and_steps"
        recipe_lines = "\n".join(line for line in raw.splitlines()
                                 if not IMAGE_LINE.fullmatch(line))
        if not set(QUANTITY.findall(recipe_lines)).issubset(set(QUANTITY.findall(clean))):
            return "quantity_loss"
        return None
    if (len(H1.findall(clean)) > 1 or len(TOP_STEP_HEADING.findall(clean)) > 1
            or len(TOP_INGREDIENT_HEADING.findall(clean)) > 1):
        return "multiple_recipe_titles"
    if not INGREDIENT_HEADING.search(clean):
        return "missing_ingredients"
    if not STEP_HEADING.search(clean) or len(NUMBERED_STEP.findall(clean)) < 2:
        return "missing_steps"
    if not any(char.isdigit() for char in clean):
        return "missing_quantities_and_steps"
    recipe_lines = "\n".join(line for line in raw.splitlines()
                             if not IMAGE_LINE.fullmatch(line))
    if not set(QUANTITY.findall(recipe_lines)).issubset(set(QUANTITY.findall(clean))):
        return "quantity_loss"
    return None


def normalized_hash(text: str) -> str:
    compact = "".join(char for char in unicodedata.normalize("NFKC", text).lower()
                      if char.isalnum())
    return hashlib.sha256(compact.encode("utf-8")).hexdigest()


def ngrams(text: str, size: int = 3) -> frozenset[str]:
    compact = "".join(char for char in unicodedata.normalize("NFKC", text).lower()
                      if char.isalnum())
    return frozenset(compact[index:index + size] for index in range(max(0, len(compact) - size + 1)))


def jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    if not left and not right:
        return 1.0
    return len(left & right) / len(left | right) if left | right else 0.0


@dataclass(frozen=True)
class CleanRecord:
    task_id: str
    source_id: str
    source_version: int
    original_family_id: str
    url: str
    raw_hash: str
    clean_text: str
    clean_hash: str
    normalized_hash: str


def cluster(records: list[CleanRecord], threshold: float = NEAR_THRESHOLD) -> tuple[dict[str, str], list[dict]]:
    """Connected components of exact or near-duplicate edges, independent of input order."""
    if not 0 <= threshold <= 1:
        raise ValueError("invalid similarity threshold")
    records = sorted(records, key=lambda row: row.task_id)
    parent = {row.task_id: row.task_id for row in records}

    def root(source_id: str) -> str:
        while parent[source_id] != source_id:
            source_id = parent[source_id]
        return source_id

    def union(left: str, right: str) -> None:
        a, b = root(left), root(right)
        parent[max(a, b)] = min(a, b)

    grams = {row.task_id: ngrams(row.clean_text) for row in records}
    pairs = []
    for index, left in enumerate(records):
        for right in records[index + 1:]:
            score = jaccard(grams[left.task_id], grams[right.task_id])
            exact = left.normalized_hash == right.normalized_hash
            original_family = left.original_family_id == right.original_family_id
            if exact or score >= threshold or original_family:
                union(left.task_id, right.task_id)
            pairs.append({"left": left.task_id, "right": right.task_id,
                          "left_source_id": left.source_id, "right_source_id": right.source_id,
                          "left_url": left.url, "right_url": right.url,
                          "left_version": left.source_version,
                          "right_version": right.source_version,
                          "similarity": round(score, 6), "exact": exact,
                          "same_original_family": original_family})
    mapping = {row.task_id: "family-" + hashlib.sha256(root(row.task_id).encode()).hexdigest()[:24]
               for row in records}
    return mapping, pairs


def review_queue(pairs: list[dict], count: int = 100) -> list[dict]:
    """Select high, boundary and distant pairs without assigning human labels."""
    ranked = sorted(pairs, key=lambda p: (-p["similarity"], p["left"], p["right"]))
    if len(ranked) <= count:
        selected = ranked
    else:
        high = ranked[:count // 2]
        middle_start = max(count // 2, len(ranked) // 2 - count // 4)
        middle = ranked[middle_start:middle_start + count // 4]
        low = ranked[-(count - len(high) - len(middle)):]
        selected = high + middle + low
    return [{**item, "human_label": None, "human_reviewed": False} for item in selected]


def _write_jsonl(path: Path, rows: list[dict]) -> dict:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def run_cleaning(store: DataStore, output_root: Path, version: str,
                 threshold: float = NEAR_THRESHOLD) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid run version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("clean run is immutable")
    rows = store.connection.execute("""
        SELECT t.task_id,s.source_id,s.version,s.family_id,s.url,s.content_hash,s.raw_text
        FROM tasks t JOIN sources s ON s.source_id=t.source_id AND s.version=t.source_version
        WHERE t.pipeline_version IN ('t05-import-1.0','t05-1.0')
        ORDER BY s.source_id,s.version,t.task_id
    """).fetchall()
    records: list[CleanRecord] = []
    quarantined: list[dict] = []
    for row in rows:
        cleaned = clean_text(row["raw_text"])
        reason = quarantine_reason(row["raw_text"], cleaned, row["url"])
        previous = store.stage(row["task_id"], "clean")
        if reason:
            if previous and previous["status"] == "succeeded":
                raise ValueError("existing clean stage conflicts with quarantine rule")
            quarantined.append({"source_id": row["source_id"], "task_id": row["task_id"],
                                "reason": reason, "raw_hash": row["content_hash"]})
            if store.claim_stage(row["task_id"], "clean"):
                store.fail_stage(row["task_id"], "clean", reason)
            continue
        if previous and previous["status"] == "succeeded":
            if previous["payload"]["text"] != cleaned:
                raise ValueError("existing clean stage differs from current rules")
        else:
            if not store.claim_stage(row["task_id"], "clean"):
                raise ValueError("clean stage cannot be claimed within retry budget")
            store.complete_stage(row["task_id"], "clean", {"text": cleaned})
        records.append(CleanRecord(row["task_id"], row["source_id"], row["version"],
                                   row["family_id"], row["url"], row["content_hash"], cleaned,
                                   hashlib.sha256(cleaned.encode()).hexdigest(),
                                   normalized_hash(cleaned)))
    family, pairs = cluster(records, threshold)
    grouped: dict[str, list[str]] = {}
    for record in records:
        grouped.setdefault(family[record.task_id], []).append(record.task_id)
    cross_chain = {family_id: False for family_id in grouped}
    for pair in pairs:
        group = family[pair["left"]]
        if (group == family[pair["right"]] and pair["similarity"] < threshold
                and not pair["same_original_family"] and not pair["exact"]):
            cross_chain[group] = True
    output_root.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    files = {
        "clean.jsonl": _write_jsonl(target / "clean.jsonl", [
            {**record.__dict__, "family_id": family[record.task_id]} for record in records
        ]),
        "clusters.jsonl": _write_jsonl(target / "clusters.jsonl", [
            {"family_id": family_id, "task_ids": sorted(members),
             "cross_chain_review_needed": cross_chain[family_id]}
            for family_id, members in sorted(grouped.items())
        ]),
        "quarantine.jsonl": _write_jsonl(target / "quarantine.jsonl", quarantined),
        "review_pairs.jsonl": _write_jsonl(target / "review_pairs.jsonl", review_queue(pairs)),
    }
    manifest = {"version": version, "clean_version": CLEAN_VERSION,
                "threshold": threshold, "threshold_human_calibrated": False,
                "human_reviewed_pairs": 0, "training_eligible": False,
                "source_count": len(rows), "usable_count": len(records),
                "quarantine_count": len(quarantined), "cluster_count": len(grouped),
                "files": files}
    (target / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8",
    )
    return manifest
