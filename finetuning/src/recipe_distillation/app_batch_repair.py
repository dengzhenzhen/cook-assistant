"""One bounded, explicitly authorized repair pass over finalized App text failures."""

import json
from decimal import Decimal
from pathlib import Path

from service.deepseek import AIError, name_only_result, parse_result

from .app_batch_report import batch_report
from .app_teacher_live import (
    _capture_completion,
    _repair_claim,
    collect,
    receipt_sha256,
    revalidate_app_receipt,
    verify_app_response,
)
from .cost_ledger import PersistentBudget


def _would_repair(content: str) -> bool:
    try:
        if name_only_result(content) is not None:
            return False
    except AIError:
        return False
    try:
        parse_result(content, "text")
    except AIError as error:
        return bool(error.validation_hint)
    except AttributeError:
        # The App cannot produce a repair prompt for malformed container shapes.
        return False
    return False


def _record_result(report: dict, receipt: dict, refs: dict, database: Path, proof: Path,
                   initial: dict, original: PersistentBudget, budget: PersistentBudget) -> None:
    evidence = {"database": database, "proof": proof, "budget_state": budget.path,
                "initial_receipt": initial, "initial_budget_state": original.path}
    if receipt["status"] == "NEEDS_REVIEW":
        revalidate_app_receipt(receipt, **evidence)
        report["worksheet_queue"].append(refs)
        return
    # A completed but invalid repair is terminal. Missing or failed transport
    # evidence raises before the next request can be dispatched.
    response = verify_app_response(receipt, **evidence)
    try:
        _capture_completion(receipt, response)
    except ValueError as error:
        if str(error) != receipt.get("validation_error"):
            raise ValueError("repair rejection no longer matches validation") from error
        report["rejected"].append({**refs, "validation_error": str(error)})
        return
    raise ValueError("repair rejection needs explicit revalidation")


def repair_batch(plan: dict, inputs: Path, database: Path, proof: Path, original: PersistentBudget,
                 budget: PersistentBudget, model: str, limit: int, *, allow_paid: bool, api_key: str) -> dict:
    if original.path.parent.resolve() == budget.path.parent.resolve():
        raise ValueError("repairs require a separate run directory and budget")
    if model != plan["model"] or type(limit) is not int or not 1 <= limit <= budget.max_calls:
        raise ValueError("invalid App repair model or cumulative limit")
    parent = batch_report(plan, inputs, database, proof, original)
    if any(parent["counts"].get(key) for key in ("UNRESOLVED_RESERVATION", "PROVIDER_FAILURE")):
        raise ValueError("reconcile interrupted or failed initial calls before repairing")
    requests = []
    for row in parent["records"]:
        if row["status"] != "REJECTED":
            continue
        initial = json.loads(Path(row["receipt"]).read_bytes())
        if receipt_sha256(initial) != row["receipt_sha256"]:
            raise ValueError("initial response changed after report")
        if not _would_repair(initial["response"]["answer_content"]):
            continue
        output = budget.path.parent / (row["attempt_id"] + "-repair.json")
        args = (database, proof, row["source_id"], row["source_version"], model, output)
        options = {"initial_receipt": initial, "initial_budget_state": original.path, "budget": budget,
                   "input_usd_per_million": Decimal(plan["input_usd_per_million"]),
                   "output_usd_per_million": Decimal(plan["output_usd_per_million"])}
        preview = collect(*args, **options, allow_paid=False, api_key="")
        requests.append((args, options, preview, row))
    if allow_paid and limit > len(requests):
        raise ValueError("limit exceeds the number of eligible repair requests")
    prefix = requests[:limit]
    total = sum((Decimal(preview["reserved_usd"]) for _, _, preview, _ in prefix), Decimal(0))
    if total > Decimal(str(budget.max_usd)):
        raise ValueError("repair prefix exceeds hard budget")
    saved = json.loads(budget.path.read_bytes())["reservations"] if budget.path.exists() else {}
    if set(saved) - {preview["attempt_id"] for _, _, preview, _ in prefix}:
        raise ValueError("repair reservations outside the selected prefix")
    report = {"version": "app-batch-repair-1", "plan_sha256": parent["plan_sha256"],
              "eligible": len(requests), "selected": len(prefix), "reserved_upper_usd": str(total),
              "provider_calls": 0, "resumed": 0, "rejected": [], "worksheet_queue": [], "training_eligible": False,
              "status": "PREFIX_RECORDED" if allow_paid else "PREPARED_OFFLINE"}
    pending = []
    for args, options, preview, row in prefix:
        output = args[-1]
        attempt = preview["attempt_id"]
        refs = {"receipt": str(output.resolve()), "budget_state": str(budget.path.resolve()),
                "initial_receipt": row["receipt"], "initial_budget_state": row["budget_state"]}
        if not output.exists():
            if attempt in saved or _repair_claim(original.path, row["attempt_id"]).exists():
                raise ValueError("unresolved or previously claimed App repair; reconcile before resuming")
            pending.append((args, options, attempt, refs))
            continue
        receipt = json.loads(output.read_bytes())
        if (receipt["attempt_id"] != attempt or receipt["status"] not in {"NEEDS_REVIEW", "REJECTED"} or
                receipt["reserved_usd"] != preview["reserved_usd"]):
            raise ValueError("failed, interrupted or mismatched repair receipt")
        _record_result(report, receipt, refs, database, proof, options["initial_receipt"], original, budget)
        report["resumed"] += 1
    if allow_paid:
        for args, options, attempt, refs in pending:
            receipt = collect(*args, **options, allow_paid=True, api_key=api_key, expected_attempt_id=attempt)
            report["provider_calls"] += 1
            _record_result(report, receipt, refs, database, proof, options["initial_receipt"], original, budget)
    return report
