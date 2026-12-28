"""Pair two independently verified T16 matrices without selecting a model."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

from .ablation import GROUPS, ROUTES, _read_run, _row_input, compare
from .pilot_evidence import verify_real_pilot_artifacts
from .pilot_runner import _sha_report
from .pilot_training import _file_sha
from .rag_index import load_index
from .rag_routing import _source_text
from .t23_pilot import BUDGET_VERSION
from .training_protocol import messages

VERSION = "t23-four-arm-pair-1"
MODELS = {"strict_0_6b": "Qwen/Qwen3-0.6B", "comparison_0_8b": "Qwen/Qwen3.5-0.8B"}


def _hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def ordered_source_evidence(used_sources: list[dict], documents: list[dict]) -> list[dict]:
    """Resolve every persisted T14 source reference to actual indexed text."""
    by_source = {}
    for document in documents:
        key = (document["source_id"], document["source_version"])
        if key in by_source:
            raise ValueError("T23 index contains duplicate source versions")
        by_source[key] = document
    result = []
    if not isinstance(used_sources, list):
        raise ValueError("T23 RAG source references are absent")
    for reference in used_sources:
        if not isinstance(reference, dict):
            raise ValueError("T23 RAG source reference is invalid")
        key = (reference.get("source_id"), reference.get("source_version"))
        document = by_source.get(key)
        if (document is None or reference.get("family_id") != document["family_id"] or
                reference.get("raw_hash") != document["raw_hash"] or
                reference.get("role") not in {"selected_recipe_source", "terminology_reference"}):
            raise ValueError("T23 RAG source differs from reviewed index")
        text = _source_text(document)
        start, end = reference.get("start"), reference.get("end")
        if (start is None) != (end is None):
            raise ValueError("T23 RAG source range is incomplete")
        if start is not None:
            if (type(start) is not int or type(end) is not int or
                    not 0 <= start < end <= len(text) or
                    not any(chunk["start"] == start and chunk["end"] == end
                            for chunk in document["snippets"])):
                raise ValueError("T23 RAG source range is not an indexed chunk")
            text = text[start:end]
        elif reference["role"] != "selected_recipe_source":
            raise ValueError("T23 terminology reference lacks an indexed chunk")
        result.append({"role": reference["role"], "document_id": document["document_id"],
                       "source_id": key[0], "source_version": key[1],
                       "raw_hash": document["raw_hash"], "start": start, "end": end,
                       "content_sha256": hashlib.sha256(text.encode()).hexdigest()})
    return result


def _input(row: dict, group: str, route: str, documents: list[dict]) -> dict:
    if row.get("route") != route:
        raise ValueError("T23 route row changed")
    identity = _row_input(row)
    execution = row.get("execution")
    observed_tokens = execution.get("prompt_token_count") if isinstance(execution, dict) else None
    if observed_tokens is not None and (type(observed_tokens) is not int or observed_tokens < 0):
        raise ValueError("T23 observed native input token count is invalid")
    if group.endswith("rag"):
        routing = row.get("routing")
        if not isinstance(routing, dict) or not isinstance(routing.get("state"), str):
            raise ValueError("T23 RAG routing state is absent")
        sources = ordered_source_evidence(row.get("used_sources"), documents)
        ready = routing["state"] == "ready"
        prompt_sha = routing.get("model_messages_sha256")
        if ready and (not isinstance(prompt_sha, str) or len(prompt_sha) != 64):
            raise ValueError("T23 ready RAG input lacks actual message hash")
        if not ready and (prompt_sha is not None or sources):
            raise ValueError("T23 terminal RAG route has an input or source")
        return {"identity": identity, "routing_state": routing["state"],
                "terminal_result": row["final_result"] if not ready else None,
                "messages_sha256": prompt_sha, "used_sources": sources,
                "observed_input_tokens": observed_tokens,
                "estimated_routing_tokens": routing.get("prompt_tokens")}
    source = row.get("source_text")
    if source is not None and not isinstance(source, str):
        raise ValueError("T23 base source is invalid")
    expected = _hash(messages(row["request"], source, route))
    actual = execution.get("model_messages_sha256") if isinstance(execution, dict) else None
    if actual is not None and actual != expected:
        raise ValueError("T23 base actual model input differs from request")
    return {"identity": identity, "messages_sha256": expected,
            "execution_observed": actual is not None,
            "observed_input_tokens": observed_tokens}


def _verified_trials(approval_path: Path, pilot_paths: dict[str, dict[str, Path]],
                     loaded: dict) -> dict:
    """Bind four FULL_PILOT artifacts to one frozen v3 approval and route receipts."""
    if set(pilot_paths) != set(MODELS) or any(set(rows) != set(ROUTES)
                                             for rows in pilot_paths.values()):
        raise ValueError("T23 needs one real pilot per model and route")
    approval_path = approval_path.resolve()
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    try:
        approved = datetime.fromisoformat(approval["approved_at"].replace("Z", "+00:00"))
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise ValueError("T23 two-route approval date is invalid") from error
    if (approval.get("version") != BUDGET_VERSION or
            approval.get("status") != "frozen_before_training" or
            approval.get("approval_path") != str(approval_path) or
            not isinstance(approval.get("approved_by"), str) or
            not approval["approved_by"].strip() or approved.tzinfo is None or
            approval.get("routes") != list(ROUTES) or
            type(approval.get("max_trials_per_route")) is not int or
            approval["max_trials_per_route"] != 1 or
            type(approval.get("max_trials_per_model")) is not int or
            approval["max_trials_per_model"] != 2):
        raise ValueError("T23 matrix lacks one frozen two-model/two-route approval")
    identity = _hash(approval)
    receipts = {}
    totals = {}
    shared = None
    for model_key, model_name in MODELS.items():
        totals[model_key] = {"elapsed_seconds": 0.0, "spent_usd": 0.0}
        receipts[model_key] = {}
        for route in ROUTES:
            path = Path(pilot_paths[model_key][route]).resolve()
            artifact_evidence = verify_real_pilot_artifacts(path, route=route, model=model_name)
            pilot = json.loads(path.read_text(encoding="utf-8"))
            preflight = pilot.get("preflight")
            if not isinstance(preflight, dict):
                raise ValueError("T23 pilot preflight is absent")
            strict_reference = (preflight.get("reference_t15_preflight_sha256") if
                                model_key == "comparison_0_8b" else _hash({
                                    key: value for key, value in preflight.items() if key not in {
                                        "comparison_budget_identity", "comparison_budget_version",
                                        "comparison_budget_sha256", "baseline_comparison_sha256",
                                        "t23_pair_scope"}}))
            if (pilot.get("real_model_training") is not True or
                    pilot.get("execution_scope") != "FULL_PILOT" or
                    pilot.get("route") != route or
                    pilot.get("preflight_sha256") != _sha_report(preflight) or
                    preflight.get("model", {}).get("repo") != model_name or
                    preflight.get("comparison_budget_version") != BUDGET_VERSION or
                    preflight.get("comparison_budget_identity") != identity or
                    preflight.get("comparison_budget_sha256") != _file_sha(approval_path) or
                    preflight.get("baseline_comparison_sha256") != approval.get(
                        "comparison_sha256") or
                    strict_reference != approval.get("strict_preflight_sha256") or
                    preflight.get("pack_manifest_sha256") != approval.get(
                        "pack_manifest_sha256")):
                raise ValueError("T23 full pilot differs from frozen comparison approval")
            common = {key: preflight.get(key) for key in (
                "pack_manifest_sha256", "gold_manifest_sha256", "prompt_sha256",
                "response_schema_sha256", "rules_sha256", "config", "budget_sha256")}
            if shared is None:
                shared = common
            elif common != shared:
                raise ValueError("T23 route or model pilots used different frozen training data")
            for metric, cap in (("elapsed_seconds", "max_runtime_seconds_per_route"),
                                ("spent_usd", "max_spend_usd_per_route")):
                value = pilot.get(metric)
                limit = approval.get(cap)
                if (type(value) not in (int, float) or not math.isfinite(value) or value < 0 or
                        type(limit) not in (int, float) or not math.isfinite(limit) or
                        limit <= 0 or value > limit or limit != preflight["config"][
                            "max_runtime_seconds" if metric == "elapsed_seconds" else
                            "max_spend_usd"]):
                    raise ValueError("T23 route pilot exceeded its frozen budget")
                totals[model_key][metric] += value
            model_tag = "0.6b" if model_key == "strict_0_6b" else "0.8b"
            receipt_path = approval_path.parent / ".t23-trials" / (
                f"{identity}-{model_tag}-{route}.json")
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            if receipt != {"target": str(path.parent), "preflight_sha256": _hash(preflight),
                           "route": route, "model": model_name}:
                raise ValueError("T23 pilot is not the reserved model/route trial")
            for group in ("finetuned", "finetuned_rag"):
                execution = loaded[model_key][group]["manifest"]["execution_by_route"][route]
                if (execution.get("pilot_manifest_sha256") != _file_sha(path) or
                        execution.get("adapter_sha256") != artifact_evidence[
                            "adapter_model_sha256"] or
                        execution.get("adapter_config_sha256") != artifact_evidence[
                            "adapter_config_sha256"]):
                    raise ValueError("T23 matrix adapter is not from its reserved route pilot")
            receipts[model_key][route] = {"pilot_manifest_sha256": _file_sha(path),
                                          "trial_receipt_sha256": _file_sha(receipt_path),
                                          **artifact_evidence}
        for metric, cap in (("elapsed_seconds", "max_total_runtime_seconds_per_model"),
                            ("spent_usd", "max_total_spend_usd_per_model")):
            limit = approval.get(cap)
            if (type(limit) not in (int, float) or not math.isfinite(limit) or
                    limit <= 0 or totals[model_key][metric] > limit or
                    limit != 2 * approval["max_runtime_seconds_per_route" if
                    metric == "elapsed_seconds" else "max_spend_usd_per_route"]):
                raise ValueError("T23 model aggregate budget exceeds frozen approval")
    return {"approval_sha256": _file_sha(approval_path), "trial_receipts": receipts,
            "actual_totals": totals}


def compare_four_arm_matrices(strict_spec: dict, comparison_spec: dict,
                              index_dir: Path, *, approval_path: Path | None = None,
                              pilot_paths: dict[str, dict[str, Path]] | None = None) -> dict:
    """Recheck both T16 matrices, then pair exact requests and ordered RAG chunks."""
    reports = {"strict_0_6b": compare(strict_spec),
               "comparison_0_8b": compare(comparison_spec)}
    left, right = reports.values()
    if (left["stage"] != right["stage"] or
            left["dataset_sha256"] != right["dataset_sha256"] or
            left["rules_provenance"] != right["rules_provenance"] or
            left["case_count"] != right["case_count"] or
            left.get("gold_version") != right.get("gold_version")):
        raise ValueError("T23 matrices use different dataset, stage or scoring rules")
    documents, _, index = load_index(index_dir)
    if index.get("purpose") != "experiment" or index.get("experiment_eligible") is not True:
        raise ValueError("T23 comparison needs an approved experiment index")
    loaded = {}
    for model_key, spec in (("strict_0_6b", strict_spec),
                            ("comparison_0_8b", comparison_spec)):
        loaded[model_key] = {}
        for group in GROUPS:
            entry = spec["runs"][group]
            run = _read_run(Path(entry["directory"]),
                            Path(entry["reviews"]) if entry.get("reviews") else None)
            if run["manifest_sha256"] != reports[model_key]["runs"][group][
                    "manifest_sha256"]:
                raise ValueError("T23 matrix run changed while comparing")
            config = run["manifest"].get("baseline_config", run["manifest"].get("config"))
            if config.get("model") != MODELS[model_key]:
                raise ValueError("T23 matrix arm uses the wrong model")
            if group.endswith("rag") and run["binding"]["index_sha256"] != index[
                    "documents_sha256"]:
                raise ValueError("T23 RAG arm uses a different reviewed index")
            loaded[model_key][group] = run
    paired = []
    mismatches = []
    rag_inputs_by_model = {key: {} for key in MODELS}
    for group in GROUPS:
        for route in ROUTES:
            strict_rows = loaded["strict_0_6b"][group]["rows"][route]
            comparison_rows = loaded["comparison_0_8b"][group]["rows"][route]
            if len(strict_rows) != len(comparison_rows):
                raise ValueError("T23 matrix arm sizes differ")
            strict_binding = loaded["strict_0_6b"][group]["binding"]
            other_binding = loaded["comparison_0_8b"][group]["binding"]
            for field in ("dataset_role", "dataset_sha256", "backend_sha256",
                          "prompt_sha256", "decoding_sha256", "model_input_policy",
                          "index_sha256"):
                if strict_binding[field] != other_binding[field]:
                    raise ValueError("T23 matrix uncontrolled arm setting: " + field)
            for strict_row, comparison_row in zip(strict_rows, comparison_rows, strict=True):
                first = _input(strict_row, group, route, documents)
                second = _input(comparison_row, group, route, documents)
                if first["identity"] != second["identity"]:
                    raise ValueError("T23 case identity, Gold or order differs")
                if group.endswith("rag"):
                    for model_key, value in (("strict_0_6b", first),
                                             ("comparison_0_8b", second)):
                        case_key = (route, strict_row["request_id"])
                        previous = rag_inputs_by_model[model_key].setdefault(case_key, value)
                        if any(previous.get(field) != value.get(field) for field in (
                                "identity", "routing_state", "terminal_result",
                                "messages_sha256", "used_sources")):
                            raise ValueError("T23 base/finetuned RAG inputs differ within model")
                reasons = [field for field in ("routing_state", "terminal_result",
                                                  "messages_sha256", "used_sources")
                           if first.get(field) != second.get(field)]
                case = {"case_id": strict_row["request_id"], "group": group,
                        "route": route, "comparable_input": not reasons,
                        "input_difference": reasons,
                        "strict_input": first, "comparison_input": second}
                paired.append(case)
                if reasons:
                    mismatches.append({"case_id": case["case_id"], "group": group,
                                       "route": route, "fields": reasons})
    blockers = [f"{key}:{blocker}" for key, report in reports.items()
                for blocker in report["blockers"]]
    trial_evidence = None
    if approval_path is None or pilot_paths is None:
        blockers.append("four_route_full_pilot_receipts_unverified")
    else:
        trial_evidence = _verified_trials(approval_path, pilot_paths, loaded)
    if mismatches:
        blockers.append("cross_model_input_mismatch")
    return {"version": VERSION, "stage": left["stage"],
            "status": "BLOCKED" if blockers else "REVIEW_REQUIRED",
            "blockers": blockers, "winner": None,
            "dataset_sha256": left["dataset_sha256"],
            "rules_provenance": left["rules_provenance"],
            "index_documents_sha256": index["documents_sha256"],
            "trial_evidence": trial_evidence,
            "case_count": left["case_count"], "paired_arm_rows": len(paired),
            "comparable_arm_rows": len(paired) - len(mismatches),
            "input_mismatches": mismatches, "paired_inputs": paired,
            "model_matrices": reports}
