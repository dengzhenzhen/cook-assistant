"""Preflight or collect one calibrated first-turn App DeepSeek response."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from service.config import get_settings

from recipe_distillation.app_correction import corrected_worksheet, correction_template
from recipe_distillation.app_teacher_feasibility import app_feasibility
from recipe_distillation.app_teacher_live import (
    ENDPOINT,
    collect,
    receipt_sha256,
    revalidate_app_receipt,
    reviewed_sft_candidate,
)
from recipe_distillation.app_teacher_review import (
    audit_review_progress,
    review_worksheet,
    sign_review,
    verify_signoff,
    worksheet_from_validation,
)
from recipe_distillation.app_teacher_search import (
    collect_search,
    collect_search_completion,
    prepare_search_followup,
    revalidate_search_completion,
    reviewed_search_candidate,
)
from recipe_distillation.cost_ledger import PersistentBudget


def _unique_members(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key in review evidence")
        result[key] = value
    return result


def _read_review(path):
    return json.loads(path.read_bytes(), object_pairs_hook=_unique_members)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    acquire = commands.add_parser("collect")
    repair = commands.add_parser("repair")
    search_complete = commands.add_parser("complete-search")
    for command in (acquire, repair, search_complete):
        for argument in ("database", "proof", "budget-plan", "budget-state", "output"):
            command.add_argument(f"--{argument}", type=Path, required=True)
        command.add_argument("--input-usd-per-million", type=Decimal, required=True)
        command.add_argument("--output-usd-per-million", type=Decimal, required=True)
        command.add_argument("--allow-paid", action="store_true")
    acquire.add_argument("--source-id", required=True)
    acquire.add_argument("--source-version", type=int, default=1)
    acquire.add_argument("--mode", choices=("extract_text", "retrieve_by_name"), default="extract_text")
    live_search = commands.add_parser("search-live")
    for argument in ("database", "proof", "budget-plan", "budget-state", "output"):
        live_search.add_argument(f"--{argument}", type=Path, required=True)
    live_search.add_argument("--search-usd-per-call", type=Decimal, required=True)
    live_search.add_argument("--allow-paid", action="store_true")
    search = commands.add_parser("prepare-search")
    for argument in ("database", "proof", "budget-plan", "budget-state", "materials"):
        search.add_argument(f"--{argument}", type=Path, required=True)
    search_complete.add_argument("--materials", type=Path, required=True)
    search_complete.add_argument("--controlled-materials", action="store_true")
    search.add_argument("--input-usd-per-million", type=Decimal, required=True)
    search.add_argument("--output-usd-per-million", type=Decimal, required=True)
    export = commands.add_parser("export-reviewed", help="Legacy summary-only candidate; no field signoff")
    export.add_argument("--review", type=Path, required=True)
    revalidate = commands.add_parser("revalidate")
    worksheet = commands.add_parser("review-worksheet")
    progress = commands.add_parser(
        "audit-progress", help="Check one finalized receipt against an offline browser progress export",
        description="Select the given receipt from a single- or multi-record browser export. "
                    "Use the same evidence arguments as review-worksheet. Run once for each receipt. "
                    "Supported fields require source quotes; estimated fields require notes. "
                    "Results are unsigned diagnostics only, never training or Gold approval.",
    )
    progress.add_argument("--progress", type=Path, required=True)
    feasibility = commands.add_parser(
        "feasibility", help="Schedule original and canonical replies from one finalized receipt",
        description="Revalidate the receipt as for review-worksheet and run two offline scheduler checks. "
                    "No plan or approval is saved. Unspecified resources in a custom kitchen have zero capacity.",
    )
    feasibility.add_argument("--capacities", type=Path, help="JSON map of App resource IDs to counts")
    feasibility.add_argument("--cook-count", type=int, default=1)
    sign = commands.add_parser(
        "sign-review", help="Record explicit human signoff of one fully audited review",
        description="Run audit-progress first. Confirm its progress_sha256 for the same finalized receipt. "
                    "The result records a human declaration only; it cannot authorize training or Gold.",
    )
    verify = commands.add_parser("verify-signoff", help="Recheck a signoff against the original receipt and progress")
    for command in (sign, verify):
        command.add_argument("--progress", type=Path, required=True)
        command.add_argument("--reviewer", required=True)
    sign.add_argument("--confirm-human-review", action="store_true", required=True)
    sign.add_argument("--confirm-progress-sha256", required=True)
    verify.add_argument("--signoff", type=Path, required=True)
    correction = commands.add_parser(
        "correction-template", help="Export the original complete App recipe for a human to edit",
        description="Fill editor and reason, edit answer, then pass the saved JSON as --correction to "
                    "review-worksheet and every subsequent audit, signoff and verification command.",
    )
    for command in (worksheet, progress, feasibility, sign, verify):
        command.add_argument("--correction", type=Path, help="Edited correction-template bound to this receipt")
    worksheet_commands = (worksheet, progress, feasibility, sign, verify, correction)
    for command in (export, revalidate, *worksheet_commands):
        for argument in ("receipt", "database", "proof", "budget-state"):
            command.add_argument(f"--{argument}", type=Path, required=True)
    required_initial = (repair, search, live_search, search_complete)
    for command in (*required_initial, revalidate, export, *worksheet_commands):
        command.add_argument("--initial-receipt", type=Path, required=command in required_initial)
        command.add_argument("--initial-budget-state", type=Path, required=command in required_initial)
    for command in (search, search_complete, revalidate, export, *worksheet_commands):
        command.add_argument("--search-receipt", type=Path)
        command.add_argument("--search-budget-state", type=Path)
    args = parser.parse_args()
    try:
        initial_path = getattr(args, "initial_receipt", None)
        initial = _read(initial_path) if initial_path is not None else None
        initial_budget_state = getattr(args, "initial_budget_state", None)
        if (initial is None) != (initial_budget_state is None):
            raise ValueError("initial receipt and its budget state are required together")
        needs_worksheet = args.command in {"review-worksheet", "audit-progress", "feasibility",
                                           "sign-review", "verify-signoff", "correction-template"}
        if needs_worksheet or args.command in {"export-reviewed", "revalidate"}:
            receipt = _read(args.receipt)
            evidence = {"database": args.database, "proof": args.proof, "budget_state": args.budget_state,
                        "initial_receipt": initial, "initial_budget_state": initial_budget_state}
            if receipt.get("request_kind") == "search_followup":
                evidence.update({
                    "search_receipt": _read(args.search_receipt) if args.search_receipt else None,
                    "search_budget_state": args.search_budget_state,
                })
                if args.command == "export-reviewed":
                    row = reviewed_search_candidate(receipt, _read(args.review), **evidence)
                else:
                    row = revalidate_search_completion(receipt, **evidence)
                    if needs_worksheet:
                        row = worksheet_from_validation(receipt, row)
            elif args.command == "export-reviewed":
                row = reviewed_sft_candidate(receipt, _read(args.review), **evidence)
            elif needs_worksheet:
                row = review_worksheet(receipt, **evidence)
            else:
                row = revalidate_app_receipt(receipt, **evidence)
            if getattr(args, "correction", None) is not None:
                row = corrected_worksheet(row, _read_review(args.correction))
            if args.command == "correction-template":
                row = correction_template(row)
            elif args.command == "audit-progress":
                row = audit_review_progress(row, _read_review(args.progress))
            elif args.command == "sign-review":
                row = sign_review(row, _read_review(args.progress), args.reviewer,
                                  confirm_human_review=args.confirm_human_review,
                                  confirm_progress_sha256=args.confirm_progress_sha256)
            elif args.command == "verify-signoff":
                row = verify_signoff(row, _read_review(args.progress), args.reviewer, _read_review(args.signoff))
            elif args.command == "feasibility":
                capacities = _read(args.capacities) if args.capacities else None
                if args.capacities and not isinstance(capacities, dict):
                    raise ValueError("capacities file must be a JSON object")
                row = app_feasibility(row, capacities=capacities, cook_count=args.cook_count)
            print(json.dumps(row, ensure_ascii=False))
            return 0
        plan = _read(args.budget_plan)
        if plan.get("version") != "t19-budget-plan-1":
            raise ValueError("versioned T19 budget plan required")
        budget = PersistentBudget(
            args.budget_state, max_calls=plan["max_calls"], max_usd=plan["max_usd"],
            max_training_seconds=plan["max_training_seconds"], price_usd=plan["price_usd"],
        )
        if args.command == "prepare-search":
            prepared = prepare_search_followup(
                initial, _read(args.materials), database=args.database, proof=args.proof,
                initial_budget_state=initial_budget_state, budget=budget,
                input_usd_per_million=args.input_usd_per_million,
                output_usd_per_million=args.output_usd_per_million,
                search_receipt=_read(args.search_receipt) if args.search_receipt else None,
                search_budget_state=args.search_budget_state,
            )
            print(json.dumps(prepared, ensure_ascii=False))
            return 0
        settings = get_settings()
        if settings.deepseek_base_url + "/chat/completions" != ENDPOINT:
            raise ValueError("App configuration must use the official DeepSeek HTTPS endpoint")
        if args.command == "search-live":
            result = collect_search(
                initial, database=args.database, proof=args.proof, initial_budget_state=initial_budget_state,
                budget=budget, output=args.output, search_usd_per_call=args.search_usd_per_call,
                allow_paid=args.allow_paid, api_key=settings.deepseek_api_key.get_secret_value(),
            )
            print(json.dumps({field: result[field] for field in ("status", "attempt_id", "reserved_usd")}))
            return 1 if result["status"] == "REJECTED" else 0
        if args.command == "complete-search":
            result = collect_search_completion(
                initial, _read(args.materials), database=args.database, proof=args.proof,
                initial_budget_state=initial_budget_state, budget=budget, output=args.output,
                allow_paid=args.allow_paid, api_key=settings.deepseek_api_key.get_secret_value(),
                input_usd_per_million=args.input_usd_per_million,
                output_usd_per_million=args.output_usd_per_million,
                search_receipt=_read(args.search_receipt) if args.search_receipt else None,
                search_budget_state=args.search_budget_state, controlled_materials=args.controlled_materials,
            )
            summary = {field: result[field] for field in ("status", "attempt_id", "reserved_usd")}
            summary["material_mode"] = result["search_link"]["material_mode"]
            if result["status"] == "NEEDS_REVIEW":
                summary["receipt_sha256"] = receipt_sha256(result)
            print(json.dumps(summary))
            return 1 if result["status"] == "REJECTED" else 0
        if initial is None:
            source_id, version, mode = args.source_id, args.source_version, args.mode
        else:
            source = initial["source_binding"]["source"]
            source_id, version, mode = source["source_id"], source["version"], initial["input_mode"]
        receipt = collect(
            args.database, args.proof, source_id, version, settings.deepseek_model,
            args.output, budget=budget, allow_paid=args.allow_paid,
            api_key=settings.deepseek_api_key.get_secret_value(),
            input_usd_per_million=args.input_usd_per_million,
            output_usd_per_million=args.output_usd_per_million, mode=mode,
            initial_receipt=initial, initial_budget_state=initial_budget_state,
        )
        summary = {field: receipt[field] for field in ("status", "attempt_id", "reserved_usd", "input_mode")}
        if "repair_of" in receipt:
            summary["repair_of"] = receipt["repair_of"]
        if receipt["status"] == "NEEDS_REVIEW":
            summary["receipt_sha256"] = receipt_sha256(receipt)
            summary["route_result"] = receipt["capture"]["status"]
        print(json.dumps(summary))
        return 1 if receipt["status"] == "REJECTED" else 0
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
