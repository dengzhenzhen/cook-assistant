"""T12 external, prediction-bound source-support audit; never infers human decisions."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from .evaluation import _rate
from .metrics_provenance import rules_provenance
from .output_contract import (
    RESOURCE_ALIASES,
    EvidenceSpan,
    _duration_supported,
    _ingredient_quantity_supported,
    _relation,
    _resource_quantity_supported,
    _servings_supported,
)

AUDIT_VERSION = "t12-source-support-1.0"
VERDICTS = {"supported", "unsupported", "authorized_estimate", "unknown"}
TEMPERATURE = re.compile(r"\d+(?:\.\d+)?\s*(?:℃|°C|摄氏度)")


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _content_hash(value: object) -> str:
    return _sha(_json(value).encode())


def _claim(path: str, value: object, *, estimated: bool = False) -> dict:
    return {"field_path": path, "value": value, "value_sha256": _content_hash(value),
            "estimated": estimated}


def _present(source: dict, path: str) -> bool:
    current: object = source
    for component in path.replace("]", "").replace("[", ".").split("."):
        if isinstance(current, dict):
            if component not in current:
                return False
            current = current[component]
        elif isinstance(current, list) and component.isdigit() and int(component) < len(current):
            current = current[int(component)]
        else:
            return False
    return True


def assertions(row: dict, layer: str) -> list[dict]:
    """Enumerate every asserted nonstructural Recipe fact, retaining repeated fields."""
    if layer not in {"raw", "final"}:
        raise ValueError("unknown T12 audit layer")
    recipe = row.get("raw_recipe" if layer == "raw" else "final_recipe")
    if recipe is None:
        return []
    defaults = set(row.get("final_result", {}).get("program_default_fields", [])) if layer == "final" else set()
    raw_direct = (row.get("raw_object", {}).get("recipe") if layer == "raw" and
                  row.get("route") == "direct" and isinstance(row.get("raw_object"), dict)
                  else None)
    estimated = set(recipe.get("estimated_fields", []))
    found = []

    def add(path: str, value: object, *, always: bool = False) -> None:
        del always
        if path in defaults or "recipe." + path in defaults:
            return
        if (raw_direct is not None and not _present(raw_direct, path) and
                not (".temperature[" in path and _present(raw_direct, path.split(".temperature[")[0]
                                                                  + ".notes"))):
            return
        found.append(_claim(path, value, estimated=path in estimated))

    if isinstance(recipe.get("name"), str) and recipe["name"]:
        add("name", recipe["name"])
    if recipe.get("servings") is not None:
        add("servings", recipe["servings"])
    for index, ingredient in enumerate(recipe["ingredients"]):
        prefix = f"ingredients[{index}]"
        add(prefix + ".name", ingredient["name"], always=True)
        if ingredient.get("quantity"):
            add(prefix + ".quantity", ingredient["quantity"])
        if ingredient.get("unit"):
            add(prefix + ".unit", ingredient["unit"])
    task_ids = {task["id"]: task["name"] for task in recipe["tasks"]}
    for index, task in enumerate(recipe["tasks"]):
        prefix = f"tasks[{index}]"
        add(prefix + ".name", task["name"], always=True)
        if task.get("duration_seconds") is not None:
            add(prefix + ".duration_seconds", task["duration_seconds"])
        if task.get("notes"):
            add(prefix + ".notes", task["notes"])
            for temp_index, value in enumerate(TEMPERATURE.findall(task["notes"])):
                add(f"{prefix}.temperature[{temp_index}]", value)
        for resource, count in sorted(task.get("resources", {}).items()):
            add(prefix + ".resources." + resource, count)
        for dep_index, before in enumerate(task.get("dependencies", [])):
            add(f"{prefix}.dependencies[{dep_index}]", {
                "before": task_ids.get(before, before), "after": task["name"]})
    for index, hold in enumerate(recipe.get("holds", [])):
        add(f"holds[{index}]", {"resource": hold["resource"], "quantity": hold["quantity"],
                                 "start_task": task_ids.get(hold["start_task"], hold["start_task"]),
                                 "end_task": task_ids.get(hold.get("end_task"), hold.get("end_task"))})
    for index, group in enumerate(recipe.get("continuous_groups", [])):
        add(f"continuous_groups[{index}]", {"tasks": [task_ids.get(key, key)
            for key in group["task_ids"]], "max_gap_seconds": group["max_gap_seconds"]})
    return found


def _record_key(configuration: str, row: dict, layer: str) -> tuple[str, str, str, str]:
    return configuration, row["request_id"], row["route"], layer


def _binding(row: dict) -> dict:
    raw_content = row.get("raw_content")
    sources = row.get("used_sources", row.get("model_source_refs", []))
    return {"rules_sha256": row.get("rules_sha256"),
            "raw_output_sha256": _sha(raw_content.encode()) if isinstance(raw_content, str) else None,
            "raw_projection_sha256": _content_hash(row.get("raw_recipe")),
            "final_recipe_sha256": _content_hash(row.get("final_recipe")),
            "final_result_sha256": _content_hash(row["final_result"]),
            "model_source_sha256": _sha(row["source_text"].encode()) if row.get("source_text")
            is not None else None,
            "input_source_refs": sources, "used_sources_sha256": _content_hash(sources)}


def _evidence_supports_claim(row: dict, layer: str, claim: dict, spans: list[EvidenceSpan]) -> bool:
    recipe = row.get("raw_recipe" if layer == "raw" else "final_recipe")
    path = claim["field_path"]
    quoted = " ".join(span.quote for span in spans)
    ingredient_match = re.fullmatch(r"ingredients\[(\d+)\]\.(name|quantity|unit)", path)
    if ingredient_match:
        ingredient = recipe["ingredients"][int(ingredient_match[1])]
        if ingredient_match[2] == "name":
            return ingredient["name"] in quoted
        return _ingredient_quantity_supported(ingredient["name"], ingredient["quantity"],
                                              ingredient.get("unit", ""), spans, row["source_text"])
    task_match = re.fullmatch(r"tasks\[(\d+)\]\.(name|duration_seconds|notes)", path)
    if task_match:
        task = recipe["tasks"][int(task_match[1])]
        if task_match[2] == "duration_seconds":
            return task["name"] in quoted and _duration_supported(row["source_text"], task["duration_seconds"], spans)
        return str(claim["value"]) in quoted
    temperature_match = re.fullmatch(r"tasks\[(\d+)\]\.temperature\[\d+\]", path)
    if temperature_match:
        task = recipe["tasks"][int(temperature_match[1])]
        return task["name"] in quoted and str(claim["value"]) in quoted
    resource_match = re.fullmatch(r"tasks\[(\d+)\]\.resources\.([A-Za-z_]+)", path)
    if resource_match:
        task = recipe["tasks"][int(resource_match[1])]
        key = resource_match[2]
        return _resource_quantity_supported(task["resources"][key], [alias for alias, canonical
            in RESOURCE_ALIASES.items() if canonical == key], spans, operation=task["name"])
    if ".dependencies[" in path:
        try:
            _relation(spans, row["source_text"])
        except ValueError:
            return False
        value = claim["value"]
        return value["before"] in quoted and value["after"] in quoted
    if path == "name":
        return str(claim["value"]) in quoted
    if path == "servings":
        return _servings_supported(claim["value"], spans)
    if re.fullmatch(r"holds\[\d+\]", path):
        value = claim["value"]
        aliases = [alias for alias, canonical in RESOURCE_ALIASES.items()
                   if canonical == value["resource"]]
        try:
            _relation(spans, row["source_text"])
        except ValueError:
            return False
        return (_resource_quantity_supported(value["quantity"], aliases, spans)
                and value["start_task"] in quoted
                and (value["end_task"] is None or value["end_task"] in quoted))
    if re.fullmatch(r"continuous_groups\[\d+\]", path):
        value = claim["value"]
        try:
            _relation(spans, row["source_text"], continuous=True)
        except ValueError:
            return False
        return (all(name in quoted for name in value["tasks"])
                and (not value["max_gap_seconds"] or
                     _duration_supported(row["source_text"], value["max_gap_seconds"], spans)))
    return False


def _decision_valid(decision: dict, claim: dict, row: dict, layer: str) -> bool:
    if (decision.get("field_path") != claim["field_path"] or
            decision.get("value_sha256") != claim["value_sha256"] or
            decision.get("verdict") not in VERDICTS or
            not isinstance(decision.get("explanation"), str) or
            len(decision["explanation"].strip()) < 5):
        return False
    evidence = decision.get("evidence", [])
    source_text = row.get("source_text")
    if not isinstance(evidence, list):
        return False
    for span in evidence:
        if (source_text is None or not isinstance(span, dict) or
                type(span.get("start")) is not int or type(span.get("end")) is not int or
                not 0 <= span["start"] < span["end"] <= len(source_text) or
                source_text[span["start"]:span["end"]] != span.get("quote")):
            return False
    if decision["verdict"] == "supported":
        if not evidence or source_text is None:
            return False
        try:
            return _evidence_supports_claim(row, layer, claim,
                                            [EvidenceSpan.model_validate(span) for span in evidence])
        except (KeyError, TypeError, IndexError, ValueError):
            return False
    if decision["verdict"] == "authorized_estimate":
        return claim["estimated"] and isinstance(decision.get("authorization"), str) and len(
            decision["authorization"].strip()) >= 5
    return True


def audit_source_support(configurations: dict[str, list[dict]], records: list[dict],
                         *, dataset_version: str, evaluation_manifest_sha256: str) -> dict:
    """Return complete rates only after exact external review coverage of all assertions."""
    targets = {_record_key(configuration, row, layer): row
               for configuration, rows in configurations.items() for row in rows
               for layer in ("raw", "final")}
    expected_count = sum(2 * len(rows) for rows in configurations.values())
    if len(targets) != expected_count:
        raise ValueError("duplicate evaluation case or configuration")
    seen = set()
    issues = []
    totals = {"raw": Counter(), "final": Counter()}
    validated = []
    if not targets:
        issues.append({"code": "no_evaluation_rows"})
    current_rules = rules_provenance()["sha256"]
    for index, record in enumerate(records, 1):
        key = (record.get("configuration"), record.get("case_id"),
               record.get("route"), record.get("layer"))
        if key in seen:
            issues.append({"line": index, "code": "duplicate_audit_record"})
            continue
        seen.add(key)
        row = targets.get(key)
        if row is None:
            issues.append({"line": index, "code": "unmatched_prediction"})
            continue
        if (row.get("rules_sha256") != current_rules or
                record.get("rules_sha256") != current_rules or
                record.get("dataset_version") != dataset_version or
                record.get("evaluation_manifest_sha256") != evaluation_manifest_sha256 or
                any(record.get(name) != value for name, value in _binding(row).items())):
            issues.append({"line": index, "code": "prediction_or_source_hash_mismatch"})
            continue
        try:
            reviewed_at = datetime.fromisoformat(record["reviewed_at"].replace("Z", "+00:00"))
        except (KeyError, TypeError, ValueError, AttributeError):
            reviewed_at = None
        if (record.get("audit_version") != AUDIT_VERSION or
                record.get("provenance") != "external_human" or
                not isinstance(record.get("reviewer_id"), str) or not record["reviewer_id"].strip() or
                reviewed_at is None or reviewed_at.tzinfo is None):
            issues.append({"line": index, "code": "review_metadata_invalid"})
            continue
        claims = assertions(row, key[3])
        decisions = record.get("decisions")
        if not isinstance(decisions, list) or len(decisions) != len(claims):
            issues.append({"line": index, "code": "assertion_coverage_mismatch"})
            continue
        by_path = {claim["field_path"]: claim for claim in claims}
        if len(by_path) != len(claims) or len({item.get("field_path") for item in decisions}) != len(decisions):
            issues.append({"line": index, "code": "duplicate_assertion"})
            continue
        if set(by_path) != {item.get("field_path") for item in decisions}:
            issues.append({"line": index, "code": "assertion_coverage_mismatch"})
            continue
        if any(not _decision_valid(item, by_path[item["field_path"]], row, key[3])
               for item in decisions):
            issues.append({"line": index, "code": "assertion_review_invalid"})
            continue
        layer = key[3]
        totals[layer]["asserted"] += len(claims)
        totals[layer]["unsupported"] += sum(item["verdict"] == "unsupported" for item in decisions)
        totals[layer]["unknown"] += sum(item["verdict"] == "unknown" for item in decisions)
        totals[layer]["supported"] += sum(item["verdict"] == "supported" for item in decisions)
        totals[layer]["authorized_estimate"] += sum(item["verdict"] == "authorized_estimate"
                                                     for item in decisions)
        totals[layer]["reviewed_records"] += 1
        validated.append({"configuration": key[0], "layer": layer, "row": row,
                          "asserted": len(claims),
                          "unsupported": sum(item["verdict"] == "unsupported" for item in decisions),
                          "unknown": sum(item["verdict"] == "unknown" for item in decisions)})
    missing = sorted(set(targets) - seen)
    if missing:
        issues.append({"code": "missing_review_records", "count": len(missing),
                       "sample_keys": [list(item) for item in missing[:10]]})
    if any(totals[layer]["unknown"] for layer in ("raw", "final")):
        issues.append({"code": "unknown_support_labels", "count": sum(
            totals[layer]["unknown"] for layer in ("raw", "final"))})
    complete = not issues and all(totals[layer]["unknown"] == 0 for layer in ("raw", "final"))

    def layer_report(layer: str, entries: list[dict]) -> dict:
        asserted = sum(item["asserted"] for item in entries)
        unsupported = sum(item["unsupported"] for item in entries)
        requests = len(entries)
        return {"asserted_fields": asserted, "unsupported_fields": unsupported,
                "unknown_fields": sum(item["unknown"] for item in entries),
                "reviewed_records": requests,
                "unsupported_rate": (_rate(unsupported, asserted) if complete else
                                     {"numerator": None, "denominator": None,
                                      "value": None, "display": "N/A"}),
                "unsupported_fields_per_N": ({"numerator": unsupported,
                    "denominator": requests, "value": unsupported / requests}
                    if complete and asserted and requests else
                    {"numerator": None, "denominator": None, "value": None, "display": "N/A"})}

    slices = {}
    for dimension in ("mode", "input_class", "source", "configuration", "route"):
        def values(item):
            row = item["row"]
            if dimension == "mode":
                return [row["mode"]]
            if dimension == "input_class":
                return row.get("strata", [])
            if dimension == "configuration":
                return [item["configuration"]]
            if dimension == "route":
                return [row["route"]]
            sources = row.get("used_sources", row.get("model_source_refs", []))
            return [f"{value['source_id']}:{value['source_version']}" for value in sources] or [
                "request_text" if row.get("source_text") else "no_source"]

        names = {name for item in validated for name in values(item)}
        if dimension == "mode":
            names.update({"extract_text", "retrieve_by_name"})
        if dimension == "input_class":
            names.update({"normal", "noisy", "insufficient", "continuous", "unseen_name"})
        names = sorted(names)
        slices[dimension] = {name: {layer: layer_report(layer, [item for item in validated
            if item["layer"] == layer and name in values(item)]) for layer in ("raw", "final")}
                             for name in names}
    return {"audit_version": AUDIT_VERSION, "complete": complete,
            "human_identity_authenticated_by_code": False,
            "expected_record_count": expected_count, "submitted_record_count": len(records),
            "issues": issues,
            "layers": {layer: {**layer_report(layer, [item for item in validated
                                               if item["layer"] == layer]),
                               "supported_fields": totals[layer]["supported"],
                               "authorized_estimates": totals[layer]["authorized_estimate"],
                               "excluded_program_defaults": sum(len(item["row"].get(
                                   "final_result", {}).get("program_default_fields", []))
                                   for item in validated if item["layer"] == layer) if layer == "final" else 0,
                               "excluded_structural_ids": sum(1 + len(item["row"].get(
                                   "raw_recipe" if layer == "raw" else "final_recipe", {}).get("tasks", []))
                                   for item in validated if item["layer"] == layer and
                                   item["row"].get("raw_recipe" if layer == "raw" else "final_recipe"))}
                       for layer in ("raw", "final")},
            "slices": slices}


def load_evaluation(directory: Path) -> dict[str, list[dict]]:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("rules_provenance") != rules_provenance():
        raise ValueError("T12/T14 evaluation rules fingerprint is absent or stale")
    files = manifest["files"]
    result = {}
    for name, info in files.items():
        if not name.endswith(".jsonl") or name == "paired.jsonl":
            continue
        content = (directory / name).read_bytes()
        if _sha(content) != info["sha256"]:
            raise ValueError("T12/T14 evaluation file hash mismatch")
        rows = [json.loads(line) for line in content.splitlines() if line]
        if any(row.get("rules_sha256") != manifest["rules_provenance"]["sha256"] for row in rows):
            raise ValueError("T12/T14 row rules fingerprint mismatch")
        if len(rows) != info["count"]:
            raise ValueError("T12/T14 evaluation file count mismatch")
        result[name.removesuffix(".jsonl")] = rows
    if (not result or not isinstance(manifest.get("case_count"), int) or
            any(len(rows) != manifest["case_count"] for rows in result.values())):
        raise ValueError("T12/T14 evaluation manifest is incomplete")
    return result


def read_reviews(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def review_queue(configurations: dict[str, list[dict]], *, dataset_version: str,
                 evaluation_manifest_sha256: str) -> list[dict]:
    """Unsigned worksheet with exact prediction bindings; never a human review."""
    queue = []
    for configuration, rows in sorted(configurations.items()):
        for row in rows:
            for layer in ("raw", "final"):
                queue.append({"audit_version": AUDIT_VERSION, "dataset_version": dataset_version,
                              "evaluation_manifest_sha256": evaluation_manifest_sha256,
                              "configuration": configuration, "case_id": row["request_id"],
                              "route": row["route"], "layer": layer, **_binding(row),
                              "provenance": "UNREVIEWED_TEMPLATE", "reviewer_id": None,
                              "reviewed_at": None,
                              "decisions": [{"field_path": item["field_path"],
                                             "value": item["value"],
                                             "value_sha256": item["value_sha256"],
                                             "estimated": item["estimated"],
                                             "verdict": None, "evidence": [],
                                             "explanation": None} for item in assertions(row, layer)]})
    return queue
