"""Build pre-split exclusion components from finalized App teacher calls."""

import hashlib
import json
from pathlib import Path

from .app_teacher import _sha
from .app_teacher_live import _json, _source_title, revalidate_app_receipt
from .app_teacher_search import revalidate_search_completion
from .split_pack import normalized_name


def _signed_rows(proof: Path) -> dict:
    signoff = json.loads(proof.read_bytes())
    manifest = (proof.parent / signoff["t06_manifest_path"]).read_bytes()
    clean = (proof.parent / signoff["clean_file_path"]).read_bytes()
    if (hashlib.sha256(manifest).hexdigest() != signoff["t06_manifest_sha256"] or
            hashlib.sha256(clean).hexdigest() != json.loads(manifest)["files"]["clean.jsonl"]["sha256"]):
        raise ValueError("T06 family snapshot changed")
    rows = [json.loads(line) for line in clean.splitlines() if line]
    indexed = {(row["source_id"], row["source_version"]): row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError("duplicate T06 source version")
    return indexed


def _source_keys(binding: dict, signed: dict) -> set[str]:
    source = binding["source"]
    row = signed[source["source_id"], source["version"]]
    if (row["raw_hash"] != binding["raw_source_sha256"] or
            row["clean_hash"] != binding["clean_source_sha256"] or not row["family_id"]):
        raise ValueError("App source differs from signed T06 group")
    name = normalized_name(_source_title(row["clean_text"]))
    if not name:
        raise ValueError("empty normalized dish name")
    return {"source:" + row["source_id"], "family:" + row["family_id"], "name:" + name,
            "content:" + row["raw_hash"], "content:" + row["clean_hash"],
            "normalized:" + row["normalized_hash"]}


def _components(members: dict[str, set[str]]) -> list[dict]:
    """Walk the bipartite receipt/key graph once, including transitive matches."""
    linked = {}
    for digest, keys in members.items():
        for key in keys:
            linked.setdefault(key, set()).add(digest)
    remaining = set(members)
    groups = []
    for seed in sorted(members):
        if seed not in remaining:
            continue
        pending = [seed]
        receipts, keys = set(), set()
        while pending:
            digest = pending.pop()
            if digest not in remaining:
                continue
            remaining.remove(digest)
            receipts.add(digest)
            for key in members[digest] - keys:
                keys.add(key)
                pending.extend(linked[key] & remaining)
        groups.append({"component_sha256": _sha(_json(sorted(keys))),
                       "receipts": sorted(receipts), "exclusion_keys": sorted(keys)})
    return groups


def exclusion_manifest(inputs: Path, database: Path, proof: Path) -> dict:
    """Revalidate every original receipt before emitting grouping evidence only."""
    specs = json.loads(inputs.read_bytes())
    if not isinstance(specs, list) or not specs:
        raise ValueError("expected a nonempty list of App receipt paths and budget states")
    signed = _signed_rows(proof)
    members, excluded = {}, []
    for spec in specs:
        if not isinstance(spec, dict) or any(not isinstance(v, str) or not v for v in spec.values()):
            raise ValueError("invalid receipt path specification")
        paths = {key: inputs.parent / value for key, value in spec.items()}
        receipt = json.loads(paths["receipt"].read_bytes())
        search = receipt.get("request_kind") == "search_followup"
        repair = receipt.get("repair_of") is not None
        expected = {"receipt", "budget_state"}
        if search or repair:
            expected.update({"initial_receipt", "initial_budget_state"})
        if search and receipt["search_link"]["material_mode"] == "verified_provider_search":
            expected.update({"search_receipt", "search_budget_state"})
        if set(paths) != expected:
            raise ValueError("receipt chain evidence paths do not match its type")
        evidence = {key: json.loads(path.read_bytes()) if key.endswith("_receipt") else path
                    for key, path in paths.items() if key != "receipt"}
        validate = revalidate_search_completion if search else revalidate_app_receipt
        result = validate(receipt, database=database, proof=proof, **evidence)
        digest = result["receipt_sha256"]
        if digest in members or digest in excluded:
            raise ValueError("duplicate App receipt")
        if result["status"] == "CONTROLLED_BASELINE_ONLY":
            excluded.append(digest)
            continue
        keys = _source_keys(receipt["source_binding"], signed)
        keys.update({"receipt:" + digest, "request:" + receipt["request_sha256"]})
        if search or repair:
            parent = receipt["search_link"]["initial"] if search else receipt["repair_of"]
            keys.add("receipt:" + parent["receipt_sha256"])
            keys.add("request:" + evidence["initial_receipt"]["request_sha256"])
        if search:
            keys.add("receipt:" + result["search_link"]["search_receipt_sha256"])
            for material in result["materials"]:
                keys.update(_source_keys(material["source_binding"], signed))
        members[digest] = keys
    return {"version": "app-exclusions-1", "training_eligible": False, "gold_eligible": False,
            "proof_sha256": hashlib.sha256(proof.read_bytes()).hexdigest(),
            "controlled_excluded": sorted(excluded), "components": _components(members)}
