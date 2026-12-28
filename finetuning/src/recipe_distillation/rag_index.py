"""T13 reviewed local recipe index with immutable, Gold-aware snapshots."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .gold_review import audit
from .output_contract import DirectOutput, LayeredOutput, convert_direct, convert_layered
from .split_pack import (
    _blocked_gold,
    _gold_snapshot,
    _leakage_checks,
    _record_text,
    alias_map,
    normalized_name,
)

INDEX_VERSION = "t13-1.1"


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class IndexConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index_version: str = INDEX_VERSION
    purpose: str = "experiment"
    max_snippet_chars: int = Field(default=500, strict=True, ge=100, le=2000)
    max_context_chars: int = Field(default=1600, strict=True, ge=100, le=8000)
    max_candidates: int = Field(default=3, strict=True, ge=1, le=10)
    near_duplicate_threshold: float = Field(default=0.88, gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def checked(self):
        if (self.index_version != INDEX_VERSION or self.purpose not in {"experiment", "runtime"} or
                self.max_context_chars < self.max_snippet_chars):
            raise ValueError("invalid T13 index configuration")
        return self


def _words(text: str, lexicon: set[str]) -> list[str]:
    """Deterministic dictionary longest-match Han segmentation; no runtime download."""
    text = unicodedata.normalize("NFKC", text).lower()
    tokens = []
    for chunk in re.findall(r"[\u3400-\u9fff]+|[a-z0-9_]+", text):
        if not re.match(r"[\u3400-\u9fff]", chunk):
            tokens.append(chunk)
            continue
        index = 0
        while index < len(chunk):
            match = next((chunk[index:index + length] for length in
                          range(min(12, len(chunk) - index), 1, -1)
                          if chunk[index:index + length] in lexicon), None)
            if match:
                tokens.append(match)
                index += len(match)
            else:
                next_starts_term = (index + 1 < len(chunk) and any(
                    chunk[index + 1:index + 1 + length] in lexicon
                    for length in range(2, min(12, len(chunk) - index - 1) + 1)))
                width = 1 if next_starts_term else min(2, len(chunk) - index)
                tokens.append(chunk[index:index + width])
                index += width
    return tokens


def _lexicon(docs: list[dict], aliases: dict[str, str]) -> set[str]:
    terms = {normalized_name(term) for doc in docs for term in (
        doc["name"], *doc["ingredients"], *doc["equipment"])}
    terms.update(aliases)
    return {term for term in terms if len(term) > 1}


def _chunks(text: str, limit: int) -> list[dict]:
    if not text:
        return []
    result = []
    for start in range(0, len(text), limit):
        end = min(start + limit, len(text))
        result.append({"start": start, "end": end, "text": text[start:end]})
    return result


def document_from_review(row: dict, raw_text: str, config: IndexConfig,
                         aliases: dict[str, str]) -> dict:
    if row["final"]["kind"] != "recipe" or row.get("source") is None:
        raise ValueError("T13 needs a source-backed approved Recipe")
    route = row["final"]["route"]
    output = row["final"]["output"]
    recipe = (convert_direct(raw_text, DirectOutput.model_validate(output)) if route == "direct" else
              convert_layered(raw_text, LayeredOutput.model_validate(output)))
    source = row["source"]
    if _sha(raw_text.encode()) != source["raw_hash"]:
        raise ValueError("reviewed source body hash mismatch")
    return {"document_id": _sha(_json({"source_id": source["source_id"],
                                          "source_version": source["source_version"]}).encode()),
            "source_id": source["source_id"], "source_version": source["source_version"],
            "family_id": source["family_id"], "raw_hash": source["raw_hash"],
            "request_sha256": row["request_sha256"], "name": recipe.name,
            "name_key": aliases.get(normalized_name(recipe.name), normalized_name(recipe.name)),
            "ingredients": [item.name for item in recipe.ingredients],
            "equipment": sorted({key for task in recipe.tasks for key in task.resources}),
            "recipe": recipe.model_dump(mode="json"),
            "snippets": _chunks(raw_text, config.max_snippet_chars)}


def build_documents(rows: list[dict], connection: sqlite3.Connection, config: IndexConfig,
                    aliases: dict[str, str], gold: list[dict] | None = None,
                    exclusion: list[dict] | None = None) -> tuple[list[dict], dict]:
    if config.purpose == "experiment" and (gold is None or exclusion is None):
        raise ValueError("experiment index requires verified frozen Gold")
    docs, excluded = [], Counter()
    blocked = _blocked_gold(gold, exclusion, connection) if gold is not None else None
    gold_name_keys = {aliases.get(normalized_name(row["request"].get("dish_name") or ""),
                                 normalized_name(row["request"].get("dish_name") or ""))
                      for row in gold or [] if row.get("source") is None}
    for row in rows:
        if row["final"]["kind"] != "recipe":
            excluded["non_recipe_review"] += 1
            continue
        raw_text, _ = _record_text(row, connection)
        if raw_text is None:
            raise ValueError("approved Recipe has no source body")
        output = row["final"]["output"]
        title = output["recipe"]["name"] if row["final"]["route"] == "direct" else output["name"]
        if blocked is not None and aliases.get(normalized_name(title), normalized_name(title)) in gold_name_keys:
            excluded["gold_equivalent_name_only_query"] += 1
            continue
        if blocked is not None:
            sources, families, hashes, texts = blocked
            item = {"source_key": (row["source"]["source_id"], row["source"]["source_version"]),
                    "family_id": row["source"]["family_id"], "raw_hash": row["source"]["raw_hash"],
                    "request_sha256": row["request_sha256"], "source_text": raw_text,
                    "request": row["request"], "split": "index"}
            try:
                _leakage_checks([item], texts, (sources, families, hashes),
                                config.near_duplicate_threshold, aliases, gold_name_keys)
            except ValueError:
                excluded["gold_family_hash_or_near_duplicate"] += 1
                continue
        docs.append(document_from_review(row, raw_text, config, aliases))
    if len({doc["document_id"] for doc in docs}) != len(docs):
        raise ValueError("duplicate reviewed source version in index")
    return sorted(docs, key=lambda item: item["document_id"]), dict(sorted(excluded.items()))


def query(docs: list[dict], text: str, aliases: dict[str, str], config: IndexConfig) -> dict:
    if not text.strip():
        raise ValueError("query cannot be blank")
    lexicon = _lexicon(docs, aliases)
    terms = _words(text, lexicon)
    canonical = aliases.get(normalized_name(text), normalized_name(text))
    tokenized = []
    for doc in docs:
        chunks = " ".join(item["text"] for item in doc["snippets"])
        fields = (doc["name"] + " " + doc["name"] + " " + doc["name"] + " " +
                  " ".join(doc["ingredients"] * 2) + " " + " ".join(doc["equipment"]) + " " + chunks)
        tokenized.append(Counter(_words(fields, lexicon)))
    frequencies = Counter(term for counts in tokenized for term in counts)
    average_length = sum(sum(counts.values()) for counts in tokenized) / len(docs) if docs else 0
    ranked = []
    for doc, counts in zip(docs, tokenized):
        length = sum(counts.values())
        score = 0.0
        for term in set(terms):
            frequency = counts[term]
            if not frequency:
                continue
            idf = math.log(1 + (len(docs) - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
            score += idf * frequency * 2.2 / (frequency + 1.2 * (
                0.25 + 0.75 * length / average_length))
        exact = canonical == doc["name_key"]
        if exact or score > 0:
            ranked.append((0 if exact else 1, -score, doc["document_id"], doc))
    ranked.sort(key=lambda item: item[:3])
    results = []
    remaining = config.max_context_chars
    for match_type, negative_score, _, doc in ranked[:config.max_candidates]:
        snippet = max(doc["snippets"], key=lambda item: (
            len(set(terms) & set(_words(item["text"], lexicon))), -item["start"]),
            default=None)
        if snippet is not None and remaining >= len(snippet["text"]):
            remaining -= len(snippet["text"])
        else:
            snippet = None
        results.append({"document_id": doc["document_id"], "name": doc["name"],
                        "source_id": doc["source_id"], "source_version": doc["source_version"],
                        "family_id": doc["family_id"], "raw_hash": doc["raw_hash"],
                        "match_type": "exact_name_or_alias" if match_type == 0 else "bm25",
                        "score": -negative_score, "reviewed_recipe": doc["recipe"],
                        "snippet": snippet})
    return {"query": text, "results": results, "ambiguous_exact_name": sum(
        item["match_type"] == "exact_name_or_alias" for item in results) > 1,
        "context_chars": config.max_context_chars - remaining}


def evaluate_queries(docs: list[dict], annotations: list[dict], aliases: dict[str, str],
                     config: IndexConfig, *, require_100: bool = True) -> dict:
    if require_100 and (len(annotations) < 100 or
                        not {"alias", "same_name", "no_result"} <= {
                            row.get("query_class") for row in annotations}):
        raise ValueError("T13 needs 100 reviewed queries across alias, same-name and no-result")
    if len({row.get("query") for row in annotations}) != len(annotations):
        raise ValueError("duplicate annotated query")
    hits = expected = wrong = wrong_results = no_result_errors = 0
    cases = []
    available = {doc["document_id"] for doc in docs}
    for row in annotations:
        if (not isinstance(row.get("reviewer_id"), str) or not row["reviewer_id"].strip() or
                not isinstance(row.get("reviewed_at"), str) or
                datetime.fromisoformat(row["reviewed_at"].replace("Z", "+00:00")).tzinfo is None or
                not isinstance(row.get("expected_document_ids"), list)):
            raise ValueError("query annotation needs reviewer, timezone and expected IDs")
        wanted = set(row["expected_document_ids"])
        if (len(wanted) != len(row["expected_document_ids"]) or not wanted <= available or
                row.get("query_class") not in {"alias", "same_name", "no_result", "ordinary"} or
                (row["query_class"] == "no_result" and wanted) or
                (row["query_class"] != "no_result" and not wanted) or
                (row["query_class"] == "same_name" and len(wanted) < 2)):
            raise ValueError("query annotation target or class is inconsistent with index")
        result = query(docs, row["query"], aliases, config)
        actual = [item["document_id"] for item in result["results"][:3]]
        expected += len(wanted)
        hits += len(wanted & set(actual))
        wrong += bool(wanted and actual and actual[0] not in wanted)
        wrong_results += len(set(actual) - wanted)
        no_result_errors += bool(not wanted and actual)
        cases.append({"query": row["query"], "query_class": row.get("query_class"),
                      "expected_document_ids": sorted(wanted), "top3": actual,
                      "needs_human_disambiguation": result["ambiguous_exact_name"],
                      "wrong_top_match": bool(wanted and actual and actual[0] not in wanted),
                      "wrong_result_count": len(set(actual) - wanted)})
    return {"query_count": len(annotations), "recall_at_3": {
        "hits": hits, "expected": expected, "value": hits / expected if expected else None},
        "wrong_top_match_count": wrong, "wrong_result_count": wrong_results,
        "no_result_false_hit_count": no_result_errors,
        "cases": cases, "human_annotation_identity_unverified": True}


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def build_index(database: Path, t06_manifest: Path, clean_file: Path, reviews_file: Path,
                catalog: Path, output_root: Path, version: str, config: IndexConfig,
                *, gold_dir: Path | None = None, query_annotations: Path | None = None) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid T13 index version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T13 index version already exists")
    if not database.is_file():
        raise ValueError("T03 source database is absent")
    if config.purpose == "experiment" and gold_dir is None:
        raise ValueError("experiment index needs verified frozen Gold")
    gold = exclusion = gold_manifest = None
    gold_manifest_sha = None
    if gold_dir is not None:
        gold, exclusion, gold_manifest, gold_manifest_sha = _gold_snapshot(gold_dir)
    review_bytes = reviews_file.read_bytes()
    audit_report, checked = audit(database, t06_manifest, clean_file, reviews_file)
    if not checked or len(checked) != len(_read_jsonl(reviews_file)) or any(item["issues"] for item in checked):
        raise ValueError("T13 needs individually approved, valid external T10 reviews")
    if (_sha(review_bytes) != audit_report["review_records_sha256"] or
            _sha(reviews_file.read_bytes()) != audit_report["review_records_sha256"]):
        raise ValueError("review file changed during T13 audit")
    records = [json.loads(line) for line in review_bytes.splitlines() if line]
    aliases, catalog_sha = alias_map(catalog)
    connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        docs, excluded = build_documents(records, connection, config, aliases, gold, exclusion)
    finally:
        connection.close()
    if not docs:
        raise ValueError("no approved Recipe survives T13 review and Gold exclusion")
    query_report = None
    annotations_sha = None
    if query_annotations is not None:
        annotations_bytes = query_annotations.read_bytes()
        annotations = [json.loads(line) for line in annotations_bytes.splitlines() if line]
        query_report = evaluate_queries(docs, annotations, aliases, config, require_100=True)
        annotations_sha = _sha(annotations_bytes)
    elif config.purpose == "experiment":
        raise ValueError("experiment index needs 100 externally annotated queries")
    if (_sha(reviews_file.read_bytes()) != _sha(review_bytes) or
            (gold_dir is not None and _gold_snapshot(gold_dir)[3] != gold_manifest_sha) or
            (query_annotations is not None and _sha(query_annotations.read_bytes()) != annotations_sha)):
        raise ValueError("T13 input changed during index build")
    output_root.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    docs_file = target / "documents.jsonl"
    docs_file.write_text("".join(_json(doc) + "\n" for doc in docs), encoding="utf-8")
    report_hash = None
    if query_report is not None:
        report_file = target / "query-report.json"
        report_file.write_text(_json(query_report) + "\n", encoding="utf-8")
        report_hash = _sha(report_file.read_bytes())
    manifest = {"index_version": INDEX_VERSION, "version": version,
                "purpose": config.purpose, "config": config.model_dump(mode="json"),
                "document_count": len(docs), "excluded": excluded,
                "source_review_sha256": _sha(review_bytes),
                "t06_manifest_sha256": _sha(t06_manifest.read_bytes()),
                "clean_sha256": _sha(clean_file.read_bytes()), "catalog_sha256": catalog_sha,
                "gold_version": gold_manifest["version"] if gold_manifest else None,
                "gold_manifest_sha256": gold_manifest_sha,
                "query_annotations_sha256": annotations_sha,
                "query_count": query_report["query_count"] if query_report else 0,
                "query_report_sha256": report_hash,
                "experiment_eligible": config.purpose == "experiment" and query_report is not None,
                "runtime_only": config.purpose == "runtime",
                "documents_sha256": _sha(docs_file.read_bytes())}
    (target / "manifest.json").write_text(_json(manifest) + "\n", encoding="utf-8")
    return manifest


def load_index(directory: Path) -> tuple[list[dict], IndexConfig, dict]:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("index_version") != INDEX_VERSION:
        raise ValueError("unsupported T13 index version")
    config = IndexConfig.model_validate(manifest["config"])
    if config.purpose != manifest.get("purpose"):
        raise ValueError("T13 index purpose mismatch")
    content = (directory / "documents.jsonl").read_bytes()
    if _sha(content) != manifest["documents_sha256"]:
        raise ValueError("T13 index snapshot hash mismatch")
    docs = [json.loads(line) for line in content.splitlines() if line]
    if len(docs) != manifest["document_count"] or len({row["document_id"] for row in docs}) != len(docs):
        raise ValueError("T13 index snapshot count or identity mismatch")
    if manifest.get("query_count", 0):
        report_file = directory / "query-report.json"
        if (not isinstance(manifest.get("query_report_sha256"), str) or
                not report_file.is_file() or
                _sha(report_file.read_bytes()) != manifest["query_report_sha256"] or
                json.loads(report_file.read_text(encoding="utf-8")).get("query_count") !=
                manifest["query_count"]):
            raise ValueError("T13 query report snapshot hash or count mismatch")
    elif manifest.get("query_report_sha256") is not None or (directory / "query-report.json").exists():
        raise ValueError("T13 query report snapshot is inconsistent")
    return docs, config, manifest
