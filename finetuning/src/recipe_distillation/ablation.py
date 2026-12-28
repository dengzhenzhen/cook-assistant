"""T16 offline four-arm comparison and two-stage decision records.

This module consumes recorded predictions. It never invokes a model or infers
that a human review, training run, or target-CPU measurement occurred.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from .ablation_execution import verify_recorded_manifest
from .evaluation import summarize
from .metrics_provenance import rules_provenance
from .source_support import audit_source_support, load_evaluation, read_reviews
from .split_pack import _gold_snapshot
from .training_protocol import messages

VERSION = "t16-ablation-1.0"
GROUPS = ("base", "base_rag", "finetuned", "finetuned_rag")
ROUTES = ("direct", "layered")
REQUIRED_BINDING = ("dataset_role", "dataset_sha256", "base_model_revision",
                    "backend_sha256", "profile_sha256", "tokenizer_sha256",
                    "prompt_sha256", "decoding_sha256",
                    "model_input_policy", "adapter_sha256", "index_sha256")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode()


def _read_run(directory: Path, review_path: Path | None) -> dict:
    raw_manifest = (directory / "manifest.json").read_bytes()
    manifest = json.loads(raw_manifest)
    if manifest.get("rules_provenance") != rules_provenance():
        raise ValueError(f"stale or absent scoring rules: {directory}")
    binding = manifest.get("ablation_binding")
    if not isinstance(binding, dict) or any(key not in binding for key in REQUIRED_BINDING):
        raise ValueError(f"missing T16 execution binding: {directory}")
    verify_recorded_manifest(manifest)
    for key in ("dataset_sha256", "base_model_revision", "backend_sha256",
                "prompt_sha256", "decoding_sha256", "model_input_policy"):
        if not isinstance(binding[key], str) or not binding[key]:
            raise ValueError(f"invalid {key}: {directory}")
    rows = load_evaluation(directory)
    names = ("direct", "layered") if "direct" in rows else ("rag_direct", "rag_layered")
    if any(name not in rows for name in names):
        raise ValueError(f"missing A/B route rows: {directory}")
    selected = {route: rows[name] for route, name in zip(ROUTES, names)}
    count = manifest["case_count"]
    if count == 0:
        raise ValueError("empty T16 evaluation set")
    ids = [[row["request_id"] for row in selected[route]] for route in ROUTES]
    if ids[0] != ids[1] or len(set(ids[0])) != count:
        raise ValueError("A/B case identity or ordering differs")
    for route in ROUTES:
        if any(row.get("route") != route or row.get("rules_sha256") !=
               manifest["rules_provenance"]["sha256"] for row in selected[route]):
            raise ValueError("row route or rule fingerprint differs")
        for row in selected[route]:
            request = row.get("request")
            if not isinstance(request, dict) or row.get("mode") != request.get("mode"):
                raise ValueError("T16 row lacks its recorded model request")
            if row.get("runner_error") is None and isinstance(row.get("raw_content"), str):
                actual = row.get("execution")
                expected_messages = (_sha(_canonical(messages(request, row["source_text"], route)))
                    if row.get("input_policy") == "request_only_base" else
                    row.get("routing", {}).get("model_messages_sha256"))
                if (not isinstance(actual, dict) or
                        actual.get("model_messages_sha256") != expected_messages or
                        not isinstance(actual.get("prompt_token_ids_sha256"), str) or
                        type(actual.get("prompt_token_count")) is not int or
                        row.get("response_model") != manifest[
                            "baseline_config" if "routing_version" in manifest else "config"]["model"]):
                    raise ValueError("T16 actual model input evidence differs from recorded request")
    audit = None
    if review_path is not None:
        audit = audit_source_support({name: rows[name] for name in names}, read_reviews(review_path),
            dataset_version=manifest.get("gold_version", binding["dataset_sha256"]),
            evaluation_manifest_sha256=_sha(raw_manifest))
    return {"manifest": manifest, "manifest_sha256": _sha(raw_manifest),
            "binding": binding, "rows": selected, "audit": audit}


def _row_input(row: dict) -> tuple:
    # A retrieved full source is an intended RAG difference; request identity,
    # Gold answer, task mode and route must remain identical.
    return (row["request_id"], row["route"], row["mode"],
            _sha(_canonical(row["request"])),
            _sha(_canonical(row["gold"])), tuple(row.get("strata", ())),
            tuple(row.get("challenge_tags", ())))


def _case_view(row: dict) -> dict:
    usage = row.get("usage")
    completion = usage.get("completion_tokens") if isinstance(usage, dict) else None
    if type(completion) is not int or completion < 0:
        completion = None
    model_ms = row.get("latency_ms")
    retrieval = row.get("routing", {}).get("retrieval_latency_ms", 0)
    if row.get("runner_error") == "routing_unavailable" and model_ms is None:
        model_ms = 0
    total_ms = (model_ms + retrieval if type(model_ms) in (int, float) and
                type(retrieval) in (int, float) and math.isfinite(model_ms) and
                math.isfinite(retrieval) and model_ms >= 0 and retrieval >= 0 else None)
    return {"accepted": row["final_result"]["status"] == "success" and
            row.get("final_recipe") is not None,
            "fallback": bool(row.get("fallback")),
            "error": row.get("runner_error") or row.get("validation_error") or
                     row["final_result"].get("error_code"),
            "total_latency_ms": total_ms, "output_tokens": completion,
            "finish_reason": row.get("finish_reason"),
            "output_truncated": row.get("finish_reason") == "length" if
                row.get("finish_reason") is not None else None}


def _paired(runs: dict) -> list[dict]:
    result = []
    for route in ROUTES:
        columns = {group: runs[group]["rows"][route] for group in GROUPS}
        for index, reference in enumerate(columns["base"]):
            result.append({"case_id": reference["request_id"], "route": route,
                           "mode": reference["mode"], "strata": reference["strata"],
                           "challenge_tags": reference.get("challenge_tags", []),
                           "groups": {group: _case_view(rows[index])
                                      for group, rows in columns.items()}})
    return result


def _distribution(rows: list[dict], field: str) -> dict:
    values = sorted(item[field] for item in rows if item[field] is not None)
    return {"N": len(rows), "known": len(values), "missing": len(rows) - len(values),
            "p50": values[math.ceil(0.5 * len(values)) - 1] if values else None,
            "p95": values[math.ceil(0.95 * len(values)) - 1] if values else None}


def compare(spec: dict) -> dict:
    """Verify four immutable report snapshots and recompute paired T12 scores."""
    if spec.get("version") != VERSION or spec.get("stage") not in {"validation", "final"}:
        raise ValueError("invalid T16 matrix version or stage")
    if set(spec.get("runs", {})) != set(GROUPS):
        raise ValueError("T16 requires exactly four groups")
    runs = {}
    for group in GROUPS:
        entry = spec["runs"][group]
        runs[group] = _read_run(Path(entry["directory"]),
                                Path(entry["reviews"]) if entry.get("reviews") else None)
        if group.endswith("rag") and "routing_version" not in runs[group]["manifest"]:
            raise ValueError("RAG arm lacks a T14 routing manifest")
        if not group.endswith("rag") and "evaluation_version" not in runs[group]["manifest"]:
            raise ValueError("base arm lacks a T12 evaluation manifest")
    anchor = runs["base"]["binding"]
    if anchor["dataset_role"] != spec["stage"]:
        raise ValueError("dataset role differs from matrix stage")
    gold_sha = None
    gold_version = None
    gold_inputs = None
    if spec["stage"] == "final":
        gold, _, gold_manifest, gold_sha = _gold_snapshot(Path(spec["gold_dir"]))
        from .model_comparison import _case_ids
        gold_inputs = {
            route: [_row_input({"request_id": case_id, "route": route,
                                "mode": record["request"]["mode"], "request": record["request"],
                                "gold": record["final"],
                                "strata": record["strata"],
                                "challenge_tags": record.get("challenge_tags", [])})
                    for case_id, record in zip(_case_ids(gold), gold, strict=True)]
            for route in ROUTES
        }
        gold_version = gold_manifest["version"]
        if anchor["dataset_sha256"] != gold_sha:
            raise ValueError("final matrix is not bound to frozen Gold")
    else:
        if spec.get("gold_dir"):
            raise ValueError("validation selection must not load Gold/test")
    reference_rows = runs["base"]["rows"]
    reference_inputs = {route: [_row_input(row) for row in reference_rows[route]]
                        for route in ROUTES}
    for group, run in runs.items():
        binding = run["binding"]
        if binding["dataset_role"] != spec["stage"] or any(binding[key] != anchor[key]
            for key in ("dataset_sha256", "base_model_revision", "backend_sha256",
                        "profile_sha256", "tokenizer_sha256", "decoding_sha256")):
            raise ValueError(f"uncontrolled dataset/model/decoding difference: {group}")
        if binding["prompt_sha256"] != runs["base_rag" if group.endswith("rag") else
                                           "base"]["binding"]["prompt_sha256"]:
            raise ValueError(f"uncontrolled route prompt difference: {group}")
        if bool(binding["adapter_sha256"]) != group.startswith("finetuned") or bool(
                binding["index_sha256"]) != group.endswith("rag"):
            raise ValueError(f"adapter/index presence differs from group: {group}")
        if (binding["adapter_sha256"] != runs["finetuned"]["binding"]["adapter_sha256"]
                and group == "finetuned_rag"):
            raise ValueError("fine-tuned groups use different adapters")
        if (binding["index_sha256"] != runs["base_rag"]["binding"]["index_sha256"]
                and group == "finetuned_rag"):
            raise ValueError("RAG groups use different indexes")
        expected_policy = "rag_index" if group.endswith("rag") else "request_only_base"
        if binding["model_input_policy"] != expected_policy:
            raise ValueError(f"wrong model input policy: {group}")
        config = run["manifest"].get("baseline_config" if group.endswith("rag") else "config")
        if not isinstance(config, dict) or config.get("model_revision") != binding[
                "base_model_revision"]:
            raise ValueError(f"model revision not bound to actual run: {group}")
        decoding = {key: config.get(key) for key in ("temperature", "seed", "max_tokens",
                                                    "timeout_seconds")}
        if _sha(_canonical(decoding)) != binding["decoding_sha256"]:
            raise ValueError(f"decoding configuration not bound to actual run: {group}")
        if group.endswith("rag") and run["manifest"].get(
                "index_documents_sha256") != binding["index_sha256"]:
            raise ValueError(f"index not bound to actual run: {group}")
        if group.startswith("finetuned") and run["manifest"].get(
                "adapter_sha256") != binding["adapter_sha256"]:
            raise ValueError(f"adapter not bound to actual run: {group}")
        if run["manifest"].get("case_count") != len(reference_inputs["direct"]):
            raise ValueError("matrix case counts differ")
        for route in ROUTES:
            rows = run["rows"][route]
            if [_row_input(row) for row in rows] != reference_inputs[route]:
                raise ValueError("matrix rows differ in case, Gold, mode or order")
            if any(row.get("input_policy") != expected_policy for row in rows):
                raise ValueError("row input policy differs from recorded execution")
            if gold_inputs is not None and reference_inputs[route] != gold_inputs[route]:
                raise ValueError("final row identity or reference differs from frozen Gold")
        if spec["stage"] == "final" and (run["manifest"].get("gold_manifest_sha256") != gold_sha
                                          or run["manifest"].get("gold_version") != gold_version):
            raise ValueError("final run Gold provenance differs")
    blockers = []
    for group, run in runs.items():
        if run["audit"] is None or not run["audit"]["complete"]:
            blockers.append(f"source_support_audit_incomplete:{group}")
    if spec["stage"] == "final":
        blockers.extend(("t01_auto_pass_fallback_targets_not_frozen",
                         "target_cpu_budget_not_frozen", "critical_edge_human_signoff_missing",
                         "t23_strict_0_6b_conclusion_missing"))
    if len(reference_inputs["direct"]) < 300 and spec["stage"] == "final":
        blockers.append("final_sample_below_300")
    summaries = {group: {route: summarize(run["rows"][route],
        dataset_version=gold_version or anchor["dataset_sha256"], config=run["binding"])
        for route in ROUTES} for group, run in runs.items()}
    paired = _paired(runs)
    aggregate = {group: {route: {
        "total_latency_ms": _distribution([case["groups"][group] for case in paired
                                            if case["route"] == route], "total_latency_ms"),
        "output_tokens": _distribution([case["groups"][group] for case in paired
                                        if case["route"] == route], "output_tokens")}
        for route in ROUTES} for group in GROUPS}
    return {"version": VERSION, "stage": spec["stage"], "status": "BLOCKED" if blockers else
            "REVIEW_REQUIRED", "blockers": blockers, "winner": None,
            "dataset_sha256": anchor["dataset_sha256"], "gold_version": gold_version,
            "rules_provenance": rules_provenance(), "case_count": len(reference_inputs["direct"]),
            "small_sample_limit": len(reference_inputs["direct"]) < 300,
            "runs": {group: {"manifest_sha256": run["manifest_sha256"],
                              "binding": run["binding"], "source_audit": run["audit"]}
                     for group, run in runs.items()},
            "summaries": summaries, "latency_and_length": aggregate, "paired": paired}


def _report_case_ids(report: dict) -> set[str]:
    case_ids = {case["case_id"] for case in report.get("paired", [])}
    if not case_ids or any(not isinstance(value, str) or not value for value in case_ids):
        raise ValueError("T16 report lacks evaluation case identities")
    return case_ids


def freeze_validation(report: dict, candidate: str, reason: str) -> dict:
    """Record an explicit human candidate choice before any final Gold report."""
    if (report.get("version") != VERSION or report.get("stage") != "validation" or
            report.get("status") != "REVIEW_REQUIRED" or candidate not in GROUPS or
            not isinstance(reason, str) or not reason.strip()):
        raise ValueError("validation evidence or candidate decision is incomplete")
    payload = {"version": VERSION, "candidate": candidate, "reason": reason.strip(),
               "validation_report_sha256": _sha(_canonical(report)),
               "validation_dataset_sha256": report["dataset_sha256"],
               "validation_case_ids": sorted(_report_case_ids(report)),
               "candidate_run_manifest_sha256": report["runs"][candidate]["manifest_sha256"],
               "candidate_binding": report["runs"][candidate]["binding"]}
    return {**payload, "freeze_sha256": _sha(_canonical(payload))}


def _candidate_quality(report: dict, candidate: str) -> dict:
    """Apply only pre-registered T01 quality thresholds, retaining N/A as failed."""
    results = {}
    for route in ROUTES:
        overall = report["summaries"][candidate][route]["overall"]
        audit = report["runs"][candidate]["source_audit"]
        raw = overall["raw"]
        final = overall["final"]
        checks = {
            "raw_json_99_5": (raw["json_parseability"]["value"], 0.995, "min"),
            "recipe_schema_99": (final["recipe_valid_per_attempted"]["value"], 0.99, "min"),
            "ingredient_f1_95": (final["ingredient_entities"]["f1"]["value"], 0.95, "min"),
            "insufficient_95": (overall["insufficient_recognition"]["value"], 0.95, "min"),
            "critical_missed_zero": (final["critical_missed_edges"]["numerator"], 0, "max"),
        }
        for component in ("quantity", "unit", "duration", "combined"):
            checks[f"numeric_{component}_95"] = (final["explicit_numeric"][component]["value"],
                                                 0.95, "min")
        support = (audit or {}).get("slices", {}).get("route", {}).get(route, {}).get(
            "final", {}).get("unsupported_rate", {})
        checks["source_unsupported_1"] = (support.get("value"), 0.01, "max")
        results[route] = {name: {"observed": observed, "target": target,
                                 "passed": observed is not None and
                                 (observed >= target if direction == "min" else observed <= target)}
                          for name, (observed, target, direction) in checks.items()}
    return results


def assess_final(report: dict, freeze: dict, *, t01_targets: dict | None = None,
                 critical_signoff: dict | None = None, cpu_report: dict | None = None,
                 t23_report: dict | None = None) -> dict:
    """Fail closed on release gates; do not turn a comparison into auto-approval."""
    if (report.get("version") != VERSION or report.get("stage") != "final" or
            freeze.get("version") != VERSION or set(report.get("runs", {})) != set(GROUPS)):
        raise ValueError("final assessment needs a frozen validation candidate")
    payload = {key: value for key, value in freeze.items() if key != "freeze_sha256"}
    if freeze.get("freeze_sha256") != _sha(_canonical(payload)) or freeze.get(
            "validation_dataset_sha256") == report["dataset_sha256"]:
        raise ValueError("invalid freeze or validation/test dataset overlap")
    validation_ids = freeze.get("validation_case_ids")
    if not isinstance(validation_ids, list) or not validation_ids or any(
            not isinstance(value, str) or not value for value in validation_ids):
        raise ValueError("T16 freeze lacks validation case identities")
    if set(validation_ids) & _report_case_ids(report):
        raise ValueError("validation/test case overlap")
    candidate = freeze["candidate"]
    if candidate not in GROUPS:
        raise ValueError("invalid frozen candidate")
    validation_binding = freeze["candidate_binding"]
    final_binding = report["runs"][candidate]["binding"]
    if (validation_binding.get("dataset_role") != "validation"
            or final_binding.get("dataset_role") != "final"
            or validation_binding.get("dataset_sha256") != freeze["validation_dataset_sha256"]
            or final_binding.get("dataset_sha256") != report["dataset_sha256"]):
        raise ValueError("candidate dataset binding differs from its report")
    configuration_keys = set(REQUIRED_BINDING) - {"dataset_role", "dataset_sha256"}
    if any(key not in validation_binding or key not in final_binding
           or validation_binding[key] != final_binding[key] for key in configuration_keys):
        raise ValueError("final candidate configuration changed after validation freeze")
    blockers = list(report["blockers"])
    quality = _candidate_quality(report, candidate)
    for route, checks in quality.items():
        blockers.extend(f"quality:{route}:{name}" for name, check in checks.items()
                        if not check["passed"])
    # No current T01 performance targets, measured target CPU report, or human
    # sign-off exist. External records are surfaced for review, never auto-trusted.
    for code, evidence in (("t01_auto_pass_fallback_targets_not_frozen", t01_targets),
                           ("target_cpu_budget_not_frozen", cpu_report),
                           ("critical_edge_human_signoff_missing", critical_signoff),
                           ("t23_strict_0_6b_conclusion_missing", t23_report)):
        if evidence is None:
            continue
        # A self-declared status never proves the external freeze, target CPU,
        # human sign-off or strict 0.6B outcome. Keep the gate blocked until a
        # dedicated verifier for that artifact exists.
        del code, evidence
    return {"version": VERSION, "status": "BLOCKED" if blockers else "HUMAN_DECISION_REQUIRED",
            "candidate": candidate, "winner": None, "blockers": blockers,
            "quality_gates": quality,
            "validation_report_sha256": freeze["validation_report_sha256"],
            "final_dataset_sha256": report["dataset_sha256"],
            "final_report_sha256": _sha(_canonical(report)),
            "quality_gate_automatically_approved": False}
