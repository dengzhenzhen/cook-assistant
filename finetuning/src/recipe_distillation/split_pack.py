"""T11 audited family split, leakage checks and tokenized training messages."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import sqlite3
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .cleaning import jaccard, ngrams, normalized_hash
from .contract import TaskRequest
from .data_store import DataStore
from .gold_review import SourceRef, _request_hash, audit
from .teacher import _calibration_sources
from .training_protocol import (
    PROMPT_SHA256,
    PROMPT_VERSION,
    PROTOCOL_VERSION,
    SCHEMA_SHA256,
    expected_answer,
    messages,
    validate_answer,
)

PACK_VERSION = "t11-1.0"
CATEGORY_TARGETS = {"normal": 0.50, "noisy": 0.20, "complex": 0.15,
                    "missing": 0.10, "retrieval_negative": 0.05}
SPLITS = ("train", "validation", "test", "challenge")


class PackConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pack_version: str = PACK_VERSION
    seed: int = Field(strict=True)
    route_for_non_success: str = "layered"
    train_fraction: float = 0.8
    validation_fraction: float = 0.1
    test_fraction: float = 0.1
    category_tolerance: float = 0.05
    max_context_tokens: int = Field(default=4096, strict=True, gt=0)
    max_answer_tokens: int = Field(default=2048, strict=True, gt=0)
    min_train_samples: int = Field(default=2000, strict=True, ge=2000)
    augment_trailing_newline: bool = True

    @model_validator(mode="after")
    def checked(self):
        if (self.pack_version != PACK_VERSION or self.route_for_non_success not in {"direct", "layered"} or
                any(not math.isfinite(value) or value <= 0 for value in (
                    self.train_fraction, self.validation_fraction, self.test_fraction)) or
                abs(self.train_fraction + self.validation_fraction + self.test_fraction - 1) > 1e-9 or
                not math.isfinite(self.category_tolerance) or not 0 <= self.category_tolerance <= 0.05 or
                self.max_answer_tokens > self.max_context_tokens):
            raise ValueError("invalid T11 pack configuration")
        return self


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def source_origin(url: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    parts = [part.lower() for part in parsed.path.split("/") if part]
    if host in {"github.com", "gitlab.com", "raw.githubusercontent.com"} and len(parts) >= 2:
        provider = "github" if host in {"github.com", "raw.githubusercontent.com"} else "gitlab"
        return f"{provider}:{parts[0]}/{parts[1]}"
    return host


def normalized_name(name: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", name).lower() if char.isalnum())


def alias_map(catalog: Path) -> tuple[dict[str, str], str]:
    parent: dict[str, str] = {}
    content = catalog.read_bytes()

    def root(name: str) -> str:
        parent.setdefault(name, name)
        if parent[name] != name:
            parent[name] = root(parent[name])
        return parent[name]

    def union(left: str, right: str) -> None:
        a, b = root(left), root(right)
        parent[max(a, b)] = min(a, b)

    with io.StringIO(content.decode("utf-8"), newline="") as stream:
        for row in csv.DictReader(stream):
            canonical = normalized_name(row["normalized_name"])
            for name in (row["name"], row["normalized_name"], *row["aliases"].split(";")):
                key = normalized_name(name)
                if key:
                    union(canonical, key)
    return {name: root(name) for name in parent}, _sha(content)


def _record_text(record: dict, connection: sqlite3.Connection) -> tuple[str | None, str | None]:
    source = record.get("source")
    if source is None:
        return None, None
    row = connection.execute("SELECT raw_text,url,content_hash FROM sources WHERE source_id=? AND version=?",
                             (source["source_id"], source["source_version"])).fetchone()
    if row is None or row["content_hash"] != source["raw_hash"]:
        raise ValueError("review source is absent or changed")
    return row["raw_text"], source_origin(row["url"])


def _category(record: dict) -> str:
    tags = set(record.get("challenge_tags", []))
    strata = set(record.get("strata", []))
    if "retrieval_negative" in tags:
        return "retrieval_negative"
    if record["final"]["kind"] == "non_success" or "insufficient" in strata:
        return "missing"
    if "continuous" in strata:
        return "complex"
    if "noisy" in strata:
        return "noisy"
    return "normal"


def _name(record: dict) -> str | None:
    if record["final"]["kind"] == "recipe":
        output = record["final"]["output"]
        return output["recipe"]["name"] if record["final"]["route"] == "direct" else output["name"]
    return record["request"].get("dish_name")


def _family(record: dict, aliases: dict[str, str] | None = None) -> str:
    source = record.get("source")
    if source is not None:
        return source["family_id"]
    if aliases is None:
        return "request-" + record["request_sha256"]
    name = normalized_name(record["request"].get("dish_name") or "")
    if not name:
        return "request-" + record["request_sha256"]
    canonical = (aliases or {}).get(name, name)
    return "request-" + record["request"]["mode"] + ":" + canonical


def _split_rank(seed: int, family: str) -> float:
    digest = _sha(f"{seed}:{family}".encode())
    return int(digest[:16], 16) / 16**16


def assign_families(records: list[dict], config: PackConfig,
                    aliases: dict[str, str] | None = None) -> dict[str, str]:
    """Assign each family once; challenge families are selected before base splits."""
    grouped: dict[str, list[dict]] = {}
    for record in records:
        grouped.setdefault(_family(record, aliases), []).append(record)
    assignment = {}
    for family, members in sorted(grouped.items()):
        tags = set().union(*(set(item.get("challenge_tags", [])) for item in members))
        strata = set().union(*(set(item.get("strata", [])) for item in members))
        if tags & {"unseen_name", "unseen_source"} or "unseen_name" in strata:
            assignment[family] = "challenge"
            continue
        rank_identity = (min("request-" + item["request_sha256"] for item in members)
                         if members[0].get("source") is None else family)
        rank = _split_rank(config.seed, rank_identity)
        assignment[family] = ("train" if rank < config.train_fraction else
                              "validation" if rank < config.train_fraction + config.validation_fraction
                              else "test")
    return assignment


def _gold_snapshot(path: Path) -> tuple[list[dict], list[dict], dict, str]:
    if not (path / "manifest.json").is_file():
        raise ValueError("T10 frozen gold manifest is absent")
    manifest_bytes = (path / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    if (manifest.get("ready_to_freeze") is not True or
            not 300 <= manifest.get("accepted_records", 0) <= 500 or
            manifest.get("purpose") != "evaluation_only_no_training_or_rag_answers"):
        raise ValueError("T10 frozen gold manifest is not eligible")
    snapshots = {}
    for name in ("gold.jsonl", "exclusion.jsonl"):
        content = (path / name).read_bytes()
        if _sha(content) != manifest["files"][name]["sha256"]:
            raise ValueError("T10 gold file hash mismatch")
        snapshots[name] = [json.loads(line) for line in content.splitlines() if line]
    gold, exclusion = snapshots["gold.jsonl"], snapshots["exclusion.jsonl"]
    if (len(gold) != len(exclusion) or len(gold) != manifest["accepted_records"] or
            any(len(snapshots[name]) != manifest["files"][name]["count"]
                for name in snapshots)):
        raise ValueError("T10 gold/exclusion content mismatch")
    seen = set()
    for row, blocked in zip(gold, exclusion):
        try:
            request = TaskRequest.model_validate(row["request"])
            source = SourceRef.model_validate(row["source"]) if row["source"] is not None else None
            digest = _request_hash(request)
            expected = {"request_sha256": digest,
                        "source_id": source.source_id if source else None,
                        "source_version": source.source_version if source else None,
                        "family_id": source.family_id if source else None,
                        "raw_hash": source.raw_hash if source else None,
                        "clean_hash": source.clean_hash if source else None}
            identity = ((source.source_id, source.source_version) if source else ("request", digest))
            if row["request_sha256"] != digest or blocked != expected or identity in seen:
                raise ValueError("T10 gold/exclusion provenance mismatch")
            seen.add(identity)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("T10 gold/exclusion provenance mismatch") from error
    return gold, exclusion, manifest, _sha(manifest_bytes)


def _blocked_gold(gold: list[dict], exclusion: list[dict],
                  connection: sqlite3.Connection) -> tuple[set, set, set, list[str]]:
    sources = {(row["source_id"], row["source_version"]) for row in exclusion if row["source_id"]}
    families = {row["family_id"] for row in exclusion if row["family_id"]}
    hashes = {row["raw_hash"] for row in exclusion if row["raw_hash"]}
    requests = {row["request_sha256"] for row in exclusion if row["source_id"] is None}
    texts = []
    for item in gold:
        raw, _ = _record_text(item, connection)
        value = raw if raw is not None else item["request"].get("dish_name", "")
        texts.append(value)
    return sources, families, hashes | requests, texts


def _leakage_checks(items: list[dict], gold_texts: list[str], gold_blocked: tuple[set, set, set],
                    threshold: float, aliases: dict[str, str] | None = None,
                    gold_name_keys: set[str] | None = None) -> None:
    if aliases is None:
        aliases, _ = alias_map(Path(__file__).resolve().parents[2] / "catalog/seeds.csv")
    if gold_name_keys is None:
        gold_name_keys = {aliases.get(normalized_name(text), normalized_name(text))
                          for text in gold_texts}
    blocked_sources, blocked_families, blocked_hashes = gold_blocked
    groups: dict[str, list[dict]] = {}
    gold_grams = [(text, ngrams(text)) for text in gold_texts]
    for item in items:
        if (item["source_key"] in blocked_sources or item["family_id"] in blocked_families or
                item["raw_hash"] in blocked_hashes or
                (item["source_key"] is None and item["request_sha256"] in blocked_hashes)):
            raise ValueError("gold source, family, hash or request leaked into pack")
        text = item["source_text"] or item["request"].get("dish_name", "")
        name_key = aliases.get(normalized_name(text), normalized_name(text))
        if item["source_key"] is None and name_key in gold_name_keys:
            raise ValueError("gold source-free dish name or alias leaked into pack")
        grams = ngrams(text)
        for gold_text, other in gold_grams:
            if (normalized_hash(text) == normalized_hash(gold_text) or
                    (grams and other and jaccard(grams, other) >= threshold)):
                raise ValueError("near-duplicate gold input leaked into pack")
        groups.setdefault(item["split"], []).append({"text": text, "grams": grams,
                                                      "family": item["family_id"],
                                                      "normalized": (name_key if item["source_key"] is None
                                                                     else normalized_hash(text))})
    for index, left_split in enumerate(SPLITS):
        for right_split in SPLITS[index + 1:]:
            for left in groups.get(left_split, []):
                for right in groups.get(right_split, []):
                    if (left["family"] == right["family"] or
                            left["normalized"] == right["normalized"] or
                            (left["grams"] and right["grams"] and
                             jaccard(left["grams"], right["grams"]) >= threshold)):
                        raise ValueError("family, exact or near-duplicate crosses pack splits")


def _token_counts(tokenizer, chat: list[dict], answer: str) -> dict:
    prompt = tokenizer.apply_chat_template(chat[:2], tokenize=True,
                                           add_generation_prompt=True, enable_thinking=False)
    full = tokenizer.apply_chat_template(chat, tokenize=True,
                                         add_generation_prompt=False, enable_thinking=False)
    target = tokenizer.encode(answer, add_special_tokens=False)
    return {"input_tokens": len(prompt), "answer_tokens": len(target), "total_tokens": len(full)}


def _length_summary(samples: list[dict]) -> dict:
    lengths = sorted(item["token_counts"]["total_tokens"] for item in samples)
    if not lengths:
        return {"count": 0, "p50": None, "p90": None, "p99": None, "max": None}
    return {"count": len(lengths), "p50": lengths[math.ceil(0.50 * len(lengths)) - 1],
            "p90": lengths[math.ceil(0.90 * len(lengths)) - 1],
            "p99": lengths[math.ceil(0.99 * len(lengths)) - 1], "max": lengths[-1]}


def build_examples(records: list[dict], connection: sqlite3.Connection, config: PackConfig,
                   tokenizer, aliases: dict[str, str] | None = None) -> tuple[list[dict], list[dict]]:
    assignment = assign_families(records, config, aliases)
    output, oversize = [], []
    for record in sorted(records, key=lambda item: item["request_sha256"]):
        source_text, host = _record_text(record, connection)
        family = _family(record, aliases)
        route = record["final"]["route"] or config.route_for_non_success
        answer = expected_answer(record["final"])
        variants = [(source_text, False)]
        if config.augment_trailing_newline and assignment[family] == "train" and source_text:
            variants.append((source_text + "\n", True))
        for variant_text, augmented in variants:
            kind = validate_answer(variant_text, route, answer)
            chat = [*messages(record["request"], variant_text, route),
                    {"role": "assistant", "content": _json(answer)}]
            counts = _token_counts(tokenizer, chat, chat[2]["content"])
            item = {"sample_id": _sha(_json({"request": record["request_sha256"],
                                               "answer": answer, "variant": variant_text}).encode()),
                    "request_sha256": record["request_sha256"], "source_key": (
                        record["source"]["source_id"], record["source"]["source_version"])
                    if record.get("source") else None,
                    "raw_hash": _sha(variant_text.encode()) if variant_text else None,
                    "source_text": variant_text, "source_origin": host, "family_id": family,
                    "request": record["request"],
                    "source_free_name_key": (aliases or {}).get(normalized_name(
                        record["request"].get("dish_name") or ""), normalized_name(
                        record["request"].get("dish_name") or "")) if source_text is None else None,
                    "split": assignment[family], "category": _category(record),
                    "challenge_tags": sorted(set(record["challenge_tags"]) |
                                             ({"unseen_name"} if "unseen_name" in record["strata"] else set())),
                    "name": _name(record),
                    "augmented": augmented, "mode": record["request"]["mode"], "route": route,
                    "response_kind": kind, "protocol_version": PROTOCOL_VERSION,
                    "prompt_version": PROMPT_VERSION, "prompt_sha256": PROMPT_SHA256,
                    "response_schema_sha256": SCHEMA_SHA256,
                    "messages": chat, "token_counts": counts}
            if (counts["total_tokens"] > config.max_context_tokens or
                    counts["answer_tokens"] > config.max_answer_tokens):
                oversize.append(item)
            else:
                output.append(item)
    return output, oversize


def _coverage_gate(samples: list[dict], config: PackConfig) -> dict:
    train = [item for item in samples if item["split"] == "train"]
    unique = {}
    for item in train:
        text = item["source_text"] or item["request"].get("dish_name", "")
        key = item.get("source_free_name_key") or normalized_hash(text)
        answer = item["messages"][2]["content"]
        previous = unique.get(key)
        if previous is not None and (previous["messages"][2]["content"] != answer or
                                     previous["category"] != item["category"]):
            raise ValueError("duplicate normalized input has conflicting labels")
        if previous is None:
            unique[key] = item
    counts = Counter(item["category"] for item in unique.values())
    if len(unique) < config.min_train_samples:
        raise ValueError(f"T11 needs at least {config.min_train_samples} distinct validated train samples")
    if any(not any(item["split"] == split for item in samples)
           for split in ("validation", "test", "challenge")):
        raise ValueError("validation, test and challenge must all be nonempty")
    tags = {tag for item in samples if item["split"] == "challenge"
            for tag in item["challenge_tags"]}
    if not {"unseen_name", "unseen_source"} <= tags:
        raise ValueError("challenge needs unseen-name and unseen-source records")
    for category, target in CATEGORY_TARGETS.items():
        if abs(counts[category] / len(unique) - target) > config.category_tolerance:
            raise ValueError(f"training category ratio outside tolerance: {category}")
    return {"train_validated_distinct_count": len(unique),
            "train_original_count": sum(not item.get("augmented", False) for item in train),
            "train_augmented_count": sum(item.get("augmented", False) for item in train),
            "train_category_counts": dict(sorted(counts.items())),
            "train_category_targets": CATEGORY_TARGETS}


def _challenge_gate(samples: list[dict], gold: list[dict], connection: sqlite3.Connection,
                    aliases: dict[str, str]) -> None:
    ordinary = [item for item in samples if item["split"] != "challenge"]
    ordinary_origins = {item["source_origin"] for item in ordinary if item["source_origin"]}
    ordinary_names = {aliases.get(normalized_name(item["name"]), normalized_name(item["name"]))
                      for item in ordinary if item["name"]}
    challenges = [item for item in samples if item["split"] == "challenge"]
    for item in challenges:
        tags = set(item["challenge_tags"])
        name = normalized_name(item["name"] or "")
        if ("unseen_name" in tags and not name) or (
            "unseen_source" in tags and not item["source_origin"]
        ):
            raise ValueError("challenge tag lacks a real name or source origin")
        if "unseen_name" in tags and aliases.get(name, name) in ordinary_names:
            raise ValueError("challenge dish name or alias appears outside challenge")
        if "unseen_source" in tags and item["source_origin"] in ordinary_origins:
            raise ValueError("challenge source repository/domain appears outside challenge")
    for row in gold:
        tags = set(row.get("challenge_tags", [])) | set(row.get("strata", []))
        if "unseen_name" in tags:
            name = normalized_name(_name(row) or "")
            if aliases.get(name, name) in ordinary_names:
                raise ValueError("gold unseen-name challenge appears in pack")
        if "unseen_source" in tags:
            _, origin = _record_text(row, connection)
            if not origin:
                raise ValueError("gold unseen-source tag lacks source origin")
            if origin in ordinary_origins:
                raise ValueError("gold unseen-source repository/domain appears in pack")


def load_pinned_tokenizer(path: Path, environment: Path):
    """Load only the pinned local student tokenizer; never fetch model weights."""
    from transformers import AutoTokenizer

    expected = json.loads(environment.read_text(encoding="utf-8"))["student"]
    tokenizer_config = path / "tokenizer_config.json"
    if not tokenizer_config.is_file() or _sha(tokenizer_config.read_bytes()) != expected["tokenizer_config_sha256"]:
        raise ValueError("local tokenizer configuration does not match T02 pin")
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True, trust_remote_code=False)
    if _sha(tokenizer.chat_template.encode()) != expected["chat_template_sha256"]:
        raise ValueError("local chat template does not match T02 pin")
    return tokenizer, {"repo": expected["repo"], "revision": expected["revision"],
                       "tokenizer_config_sha256": expected["tokenizer_config_sha256"],
                       "chat_template_sha256": expected["chat_template_sha256"]}


def _write_jsonl(path: Path, rows: list[dict]) -> dict:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(_json(row) + "\n")
    return {"count": len(rows), "sha256": _sha(path.read_bytes())}


def pack(database: Path, t06_manifest: Path, clean_file: Path, reviews_file: Path,
         gold_dir: Path, calibration_proof: Path, catalog: Path, tokenizer_dir: Path,
         environment: Path, output_root: Path, version: str, config: PackConfig) -> dict:
    """Fail closed before creating output unless all real-data gates pass."""
    if not version or any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
                          for char in version):
        raise ValueError("invalid T11 version")
    if not database.is_file():
        raise ValueError("T03 database does not exist")
    gold, exclusion, gold_manifest, gold_manifest_sha = _gold_snapshot(gold_dir)
    proof_bytes = calibration_proof.read_bytes()
    t06_manifest_bytes = t06_manifest.read_bytes()
    proof = json.loads(proof_bytes)
    if proof.get("t06_manifest_sha256") != _sha(t06_manifest_bytes):
        raise ValueError("T06 calibration proof is for another clean version")
    store = DataStore(database)
    try:
        calibrated_sources = _calibration_sources(calibration_proof, store)
    finally:
        store.close()
    audit_report, checked = audit(database, t06_manifest, clean_file, reviews_file)
    if not checked or any(item["issues"] for item in checked):
        raise ValueError("T10 training reviews contain unapproved or invalid records")
    review_bytes = reviews_file.read_bytes()
    if _sha(review_bytes) != audit_report["review_records_sha256"]:
        raise ValueError("training reviews changed after audit")
    records = [json.loads(line) for line in review_bytes.splitlines() if line]
    if len(records) != len(checked):
        raise ValueError("training review count changed after audit")
    clean_sha = _sha(clean_file.read_bytes())
    if clean_sha != json.loads(t06_manifest_bytes)["files"]["clean.jsonl"]["sha256"]:
        raise ValueError("T06 clean file changed after review audit")
    for record in records:
        source = record.get("source")
        if (record["final"]["kind"] == "recipe" and
                (source["source_id"], source["source_version"], source["clean_hash"])
                not in calibrated_sources):
            raise ValueError("training recipe is outside human-calibrated T06 sources")
    tokenizer, tokenizer_provenance = load_pinned_tokenizer(tokenizer_dir, environment)
    aliases, catalog_sha = alias_map(catalog)
    connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        samples, oversize = build_examples(records, connection, config, tokenizer, aliases)
        gold_sources, gold_families, gold_hashes, gold_texts = _blocked_gold(
            gold, exclusion, connection,
        )
        threshold = proof["calibration"]["threshold"]
        if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 < threshold <= 1:
            raise ValueError("invalid calibrated near-duplicate threshold")
        _leakage_checks(samples + oversize, gold_texts,
                        (gold_sources, gold_families, gold_hashes), threshold, aliases,
                        {aliases.get(normalized_name(row["request"].get("dish_name") or ""),
                                     normalized_name(row["request"].get("dish_name") or ""))
                         for row in gold if row.get("source") is None})
        _challenge_gate(samples, gold, connection, aliases)
    finally:
        connection.close()
    if len({item["sample_id"] for item in samples + oversize}) != len(samples) + len(oversize):
        raise ValueError("duplicate packed sample ID")
    coverage = _coverage_gate(samples, config)
    if (_sha(t06_manifest.read_bytes()) != _sha(t06_manifest_bytes) or
            _sha(calibration_proof.read_bytes()) != _sha(proof_bytes) or
            _sha(clean_file.read_bytes()) != clean_sha):
        raise ValueError("T06 input changed during packing")
    by_split = {split: sorted((item for item in samples if item["split"] == split),
                              key=lambda item: item["sample_id"]) for split in SPLITS}
    output_root.mkdir(parents=True, exist_ok=True)
    target = output_root / version
    target.mkdir()
    files = {f"{split}.jsonl": _write_jsonl(target / f"{split}.jsonl", by_split[split])
             for split in SPLITS}
    files["oversize.jsonl"] = _write_jsonl(target / "oversize.jsonl", sorted(
        oversize, key=lambda item: item["sample_id"],
    ))
    files["rag_exclusion.jsonl"] = _write_jsonl(target / "rag_exclusion.jsonl", exclusion)
    unique_origins = {item["source_origin"] for item in samples if item["source_origin"]}
    unique_inputs = {item["source_key"] or item["request_sha256"] for item in samples}
    unique_sources = {item["source_key"] for item in samples if item["source_key"]}
    manifest = {"pack_version": PACK_VERSION, "version": version,
                "config": config.model_dump(mode="json"), "protocol_version": PROTOCOL_VERSION,
                "prompt_version": PROMPT_VERSION, "prompt_sha256": PROMPT_SHA256,
                "response_schema_sha256": SCHEMA_SHA256,
                "tokenizer": tokenizer_provenance, "catalog_sha256": catalog_sha,
                "gold_manifest_sha256": gold_manifest_sha,
                "t06_manifest_sha256": _sha(t06_manifest_bytes),
                "calibration_proof_sha256": _sha(proof_bytes),
                "review_records_sha256": _sha(review_bytes),
                "gold_version": gold_manifest["version"],
                "accepted_review_records": audit_report["accepted_records"],
                "independent_input_count": len(unique_inputs),
                "independent_source_count": len(unique_sources),
                "name_only_input_count": len(unique_inputs) - len(unique_sources),
                "independent_source_origin_count": len(unique_origins),
                "augmentation_count": sum(item["augmented"] for item in samples),
                "oversize_count": len(oversize),
                "split_counts": {split: len(by_split[split]) for split in SPLITS},
                "split_ids": {split: [item["sample_id"] for item in by_split[split]] for split in SPLITS},
                "lengths": {split: _length_summary(by_split[split]) for split in SPLITS},
                "coverage": coverage, "files": files,
                "training_eligible": True, "gold_training_overlap": 0,
                "rag_examples_written": 0}
    (target / "manifest.json").write_text(_json(manifest) + "\n", encoding="utf-8")
    return manifest
