"""Unsigned source and field worksheet for App teacher candidates."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .app_teacher import _sha
from .app_teacher_live import _json, revalidate_app_receipt
from .output_contract import EvidenceSpan, _duration_supported
from .source_support import assertions


def _duration_diagnostics(worksheet: dict) -> list[dict]:
    """Flag uncertain estimates for source review without deciding factual support."""
    recipe = worksheet["canonical_answer"]
    tasks = recipe.get("tasks", [])
    if not tasks:
        return []
    texts = ([item["content"] for item in worksheet["verified_materials"]]
             if "verified_materials" in worksheet else [worksheet["source"]["text"]])
    spans = [EvidenceSpan(start=0, end=len(text), quote=text) for text in texts if text]
    markers = {path.removeprefix("recipe.") for path in recipe.get("estimated_fields", [])}
    id_counts = Counter(task["id"] for task in tasks if isinstance(task["id"], str))
    claims = {field["field_path"]: field for field in worksheet["field_reviews"]}
    diagnostics = []
    for index, task in enumerate(tasks):
        path = f"tasks[{index}].duration_seconds"
        claim = claims.get(path)
        if claim is None:
            continue
        task_id = task["id"]
        unique_id = isinstance(task_id, str) and id_counts[task_id] == 1 and task_id not in {"", "*"}
        marked = path in markers
        if unique_id:
            marked |= f"tasks.{task_id}.duration_seconds" in markers
            if not task_id.isdecimal() and re.fullmatch(r"[\w-]+", task_id):
                marked |= f"tasks[{task_id}].duration_seconds" in markers
        claim["estimated"] = marked
        note_marked = bool(re.search(r"估计|估算|预估|估时|推估", task.get("notes") or ""))
        if marked and note_marked:
            continue
        if marked:
            issue = "estimate_note_missing"
        elif note_marked:
            issue = "estimate_field_missing"
        else:
            issue = "verify_source_duration_or_mark_estimate"
        diagnostics.append({
            "field_path": path, "task_id": task["id"], "issue": issue,
            "exact_duration_mentioned_in_source": any(
                _duration_supported(span.quote, claim["value"], [span]) for span in spans
            ),
        })
    return diagnostics


def _claims(capture: dict) -> list[dict]:
    recipe = capture["training_projection"]
    if capture["status"] == "name_only_requires_search":
        return [{"field_path": key, "value": value, "value_sha256": _sha(_json(value)), "estimated": False}
                for key, value in recipe.items()]
    holds = recipe.get("holds", [])
    groups = recipe.get("continuous_groups", [])
    view = {"ingredients": [], **recipe,
            "holds": [{"quantity": None, **hold} for hold in holds],
            "continuous_groups": [{"max_gap_seconds": None, **group} for group in groups]}
    facts = assertions({"raw_recipe": view}, "raw")
    omitted = {
        f"holds[{index}]": {"quantity", "end_task"} - hold.keys() for index, hold in enumerate(holds)
    }
    omitted.update({
        f"continuous_groups[{index}]": {"max_gap_seconds"} - group.keys()
        for index, group in enumerate(groups)
    })
    for fact in facts:
        missing = omitted.get(fact["field_path"])
        if missing:
            fact["value"] = {key: value for key, value in fact["value"].items() if key not in missing}
            fact["value_sha256"] = _sha(_json(fact["value"]))
            fact["omitted_app_default_fields"] = sorted(missing)
    paths = set(recipe.get("estimated_fields", []))

    def add(path: str, value: object) -> None:
        facts.append({"field_path": path, "value": value, "value_sha256": _sha(_json(value)),
                      "estimated": path in paths or f"recipe.{path}" in paths})

    for index, ingredient in enumerate(recipe.get("ingredients", [])):
        for field in ("role", "scaling"):
            if field in ingredient:
                add(f"ingredients[{index}].{field}", ingredient[field])
    for index, task in enumerate(recipe["tasks"]):
        if "attention_type" in task:
            add(f"tasks[{index}].attention_type", task["attention_type"])
    if "max_holding_seconds" in recipe:
        add("max_holding_seconds", recipe["max_holding_seconds"])
    current = {fact["field_path"] for fact in facts}
    for index, path in enumerate(recipe.get("estimated_fields", [])):
        if path not in current and path.removeprefix("recipe.") not in current:
            add(f"estimated_fields[{index}]", path)
    for fact in facts:
        fact["estimated"] |= f"recipe.{fact['field_path']}" in paths
    return facts


def review_worksheet(receipt: dict, *, database: Path, proof: Path, budget_state: Path,
                     initial_receipt: dict | None = None, initial_budget_state: Path | None = None) -> dict:
    """Export the exact source, reply and open review decisions without accepting a candidate."""
    validation = revalidate_app_receipt(receipt, database=database, proof=proof,
                                        budget_state=budget_state, initial_receipt=initial_receipt,
                                        initial_budget_state=initial_budget_state)
    return worksheet_from_validation(receipt, validation)


def worksheet_from_validation(receipt: dict, validation: dict) -> dict:
    capture = validation["capture"]
    approval = {"receipt_sha256": validation["receipt_sha256"], "reviewer_id": None,
                "decision": None, "reason": None}
    if validation["original_status"] == "REJECTED":
        approval["capture_sha256"] = validation["capture_sha256"]
    worksheet = {
        "version": "app-teacher-review-worksheet-1",
        "status": "UNREVIEWED_TEMPLATE",
        "training_eligible": False,
        "request_kind": ("repair" if receipt.get("repair_of") is not None
                         else receipt.get("request_kind", "initial")),
        "route_result": capture["status"],
        "receipt_sha256": validation["receipt_sha256"],
        "capture_sha256": validation["capture_sha256"],
        "raw_answer_sha256": capture["raw_answer_sha256"],
        "source": capture["source"],
        "provider_request": receipt["request_payload"]["messages"][1]["content"],
        "raw_answer": capture["raw_answer_content"],
        "canonical_answer": capture["training_projection"],
        "field_reviews": [
            {**fact, "verdict": None, "evidence_quote": None, "note": None} for fact in _claims(capture)
        ],
        "approval_template": None if validation["status"] == "CONTROLLED_BASELINE_ONLY" else approval,
    }
    if "search_link" in validation:
        worksheet["search_link"] = validation["search_link"]
        worksheet["verified_materials"] = validation["materials"]
    worksheet["duration_review"] = _duration_diagnostics(worksheet)
    return worksheet


def audit_review_progress(sheet: dict, progress: dict) -> dict:
    """Check one regenerated worksheet against a possibly multi-receipt browser export."""
    if (not isinstance(progress, dict) or set(progress) != {"version", "reviewer", "records"} or
            progress["version"] != "app-teacher-review-progress-1" or
            not isinstance(progress["reviewer"], str) or not isinstance(progress["records"], list)):
        raise ValueError("invalid App review progress")
    records = {}
    for record in progress["records"]:
        if (not isinstance(record, dict) or set(record) != {"receipt_sha256", "capture_sha256", "rows"} or
                not isinstance(record["rows"], list) or
                any(not isinstance(record[key], str) or not re.fullmatch(r"[a-f0-9]{64}", record[key])
                    for key in ("receipt_sha256", "capture_sha256"))):
            raise ValueError("invalid review record")
        if record["receipt_sha256"] in records:
            raise ValueError("duplicate review receipt")
        records[record["receipt_sha256"]] = record
    selected = records.get(sheet["receipt_sha256"])
    if selected is None or selected["capture_sha256"] != sheet["capture_sha256"]:
        raise ValueError("no matching receipt and capture in progress")
    if len(selected["rows"]) != len(sheet["field_reviews"]):
        raise ValueError("review fields do not match the worksheet")
    pending, contested = [], []
    evidence_texts = ([item["content"] for item in sheet["verified_materials"]]
                      if "verified_materials" in sheet else [sheet["source"]["text"]])
    for row, field in zip(selected["rows"], sheet["field_reviews"], strict=True):
        keys = {"field_path", "value_sha256", "verdict", "evidence_quote", "note"}
        if (not isinstance(row, dict) or set(row) != keys or
                not all(isinstance(value, str) for value in row.values()) or
                row["field_path"] != field["field_path"] or row["value_sha256"] != field["value_sha256"] or
                row["verdict"] not in {"", "supported", "authorized_estimate", "unsupported", "unknown"}):
            raise ValueError("review field identity or decision is invalid")
        path = row["field_path"]
        verdict = row["verdict"]
        quote = row["evidence_quote"].strip()
        if verdict in {"unsupported", "unknown"}:
            contested.append(path)
        elif not verdict or "自动草稿" in row["note"]:
            pending.append(path)
        elif verdict == "authorized_estimate":
            if not field["estimated"]:
                contested.append(path)
            elif not row["note"].strip():
                pending.append(path)
        elif not quote:
            pending.append(path)
        elif not any(quote in text for text in evidence_texts):
            contested.append(path)
    reviewer = progress["reviewer"].strip()
    status = "READY_FOR_HUMAN_SIGNOFF"
    if contested:
        status = "NEEDS_CORRECTION"
    elif pending or not reviewer:
        status = "PENDING"
    if sheet["approval_template"] is None:
        status = "CONTROLLED_BASELINE_ONLY"
    return {
        "version": "app-teacher-progress-audit-1", "status": status,
        "receipt_sha256": sheet["receipt_sha256"], "capture_sha256": sheet["capture_sha256"],
        "progress_sha256": _sha(_json(progress)),
        "reviewer": reviewer, "record_sha256": _sha(_json(selected)), "field_count": len(selected["rows"]),
        "pending_fields": pending, "contested_fields": contested,
        "training_eligible": False, "gold_eligible": False,
    }


def _review_binding(sheet: dict, progress: dict, reviewer: str) -> dict:
    audit = audit_review_progress(sheet, progress)
    if audit["status"] != "READY_FOR_HUMAN_SIGNOFF" or not audit["field_count"]:
        raise ValueError("complete uncontested review required for this receipt")
    if not isinstance(reviewer, str) or reviewer != audit["reviewer"]:
        raise ValueError("reviewer must match the progress author")
    if _sha(sheet["raw_answer"]) != sheet["raw_answer_sha256"]:
        raise ValueError("raw answer digest mismatch")
    return {
        "version": "app-teacher-human-signoff-1", "status": "HUMAN_REVIEW_RECORDED",
        "reviewer_id": reviewer, "receipt_sha256": audit["receipt_sha256"],
        "capture_sha256": audit["capture_sha256"], "record_sha256": audit["record_sha256"],
        "progress_sha256": audit["progress_sha256"], "field_count": audit["field_count"],
        "raw_answer_sha256": sheet["raw_answer_sha256"],
        "canonical_answer_sha256": _sha(_json(sheet["canonical_answer"])),
        **({"correction": sheet["correction"]} if "correction" in sheet else {}),
        "training_eligible": False, "gold_eligible": False,
    }


def sign_review(sheet: dict, progress: dict, reviewer: str, *, confirm_human_review: bool,
                confirm_progress_sha256: str) -> dict:
    """Record the reviewer's explicit attestation, without certifying their identity."""
    binding = _review_binding(sheet, progress, reviewer)
    if confirm_human_review is not True or confirm_progress_sha256 != binding["progress_sha256"]:
        raise ValueError("explicit human confirmation of the current audit progress digest required")
    binding["signed_at"] = datetime.now(timezone.utc).isoformat()
    return {**binding, "signoff_sha256": _sha(_json(binding))}


def verify_signoff(sheet: dict, progress: dict, reviewer: str, signoff: dict) -> dict:
    """Recompute evidence bindings and detect stale or edited signoff records."""
    binding = _review_binding(sheet, progress, reviewer)
    if not isinstance(signoff, dict) or not isinstance(signoff.get("signed_at"), str):
        raise ValueError("missing signoff or timestamp")
    timestamp = datetime.fromisoformat(signoff["signed_at"])
    if timestamp.tzinfo is None or timestamp > datetime.now(timezone.utc):
        raise ValueError("invalid signoff time")
    binding["signed_at"] = signoff["signed_at"]
    expected = {**binding, "signoff_sha256": _sha(_json(binding))}
    if _json(signoff) != _json(expected):
        raise ValueError("signoff does not match this review and finalized answer")
    return {"status": "SIGNOFF_BINDINGS_VERIFIED", "signoff_sha256": expected["signoff_sha256"],
            "receipt_sha256": expected["receipt_sha256"], "training_eligible": False, "gold_eligible": False}
