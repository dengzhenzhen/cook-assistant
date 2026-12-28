"""Read-only reconciliation for App teacher batch prefixes and review queues."""

import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from .app_batch import plan_app_batch
from .app_teacher import _sha
from .app_teacher_live import (
    RECEIPT_VERSION,
    _finalized_path,
    _json,
    _verify_recorded_response,
    receipt_sha256,
    revalidate_app_receipt,
)
from .cost_ledger import LEDGER_VERSION, PersistentBudget


def _reservations(budget: PersistentBudget, cases: list[dict]) -> dict:
    if not budget.path.exists():
        return {}
    state = json.loads(budget.path.read_bytes())
    expected = {"max_calls": budget.max_calls, "max_usd": str(Decimal(str(budget.max_usd))),
                "price_usd": str(Decimal(str(budget.price_usd))),
                "max_training_seconds": str(Decimal(str(budget.max_training_seconds)))}
    saved = state["reservations"]
    if (state["version"] != LEDGER_VERSION or _json(state["plan"]) != _json(expected) or
            not isinstance(saved, dict) or len(saved) > budget.max_calls or
            set(saved) - {case["attempt_id"] for case in cases}):
        raise ValueError("batch ledger does not match its plan")
    total = Decimal(0)
    for case in cases:
        attempt = case["attempt_id"]
        if attempt in saved:
            expected = {"kind": "initial", "calls": 1, "training_seconds": "0", "usd": case["reserved_usd"]}
            if _json(saved[attempt]) != _json(expected):
                raise ValueError("mismatched batch reservation")
            total += Decimal(case["reserved_usd"])
    if total > Decimal(str(budget.max_usd)):
        raise ValueError("batch ledger exceeds budget")
    return saved


def batch_report(plan: dict, inputs: Path, database: Path, proof: Path, budget: PersistentBudget) -> dict:
    expected = plan_app_batch(inputs, database, proof, plan["model"], budget,
                              Decimal(plan["input_usd_per_million"]), Decimal(plan["output_usd_per_million"]))
    if _json(expected) != _json(plan):
        raise ValueError("batch plan does not match signed sources and verified exclusions")
    saved = _reservations(budget, plan["cases"])
    records, queue = [], []
    usage = Counter()
    for case in plan["cases"]:
        attempt = case["attempt_id"]
        path = budget.path.parent / (attempt + ".json")
        archive = _finalized_path(budget.path, attempt)
        record = {key: case[key] for key in ("source_id", "source_version", "family_id", "attempt_id")}
        records.append(record)
        if attempt not in saved:
            if path.exists() or archive.exists():
                raise ValueError("batch receipt without matching reservation")
            record["status"] = "NOT_STARTED"
            continue
        record["reserved_usd"] = case["reserved_usd"]
        if not path.exists() or not archive.exists():
            record["status"] = "UNRESOLVED_RESERVATION"
            continue
        receipt = json.loads(path.read_bytes())
        digest = receipt_sha256(receipt)
        if (json.loads(archive.read_bytes()) != {"version": RECEIPT_VERSION, "attempt_id": attempt,
                                                "capture_mode": "HTTPS", "receipt_sha256": digest} or
                receipt["capture_mode"] != "HTTPS" or receipt["attempt_id"] != attempt or
                receipt["reserved_usd"] != case["reserved_usd"] or
                receipt["request_sha256"] != case["request_sha256"] or
                _sha(_json(receipt["request_payload"])) != case["request_sha256"]):
            raise ValueError("batch receipt differs from finalized request")
        refs = {"receipt": str(path.resolve()), "budget_state": str(budget.path.resolve())}
        record.update(refs, receipt_sha256=digest, status=receipt["status"])
        response = receipt["response"]
        tokens = response.get("usage")
        if tokens is not None:
            if (set(tokens) != {"prompt_tokens", "completion_tokens", "total_tokens"} or
                    any(type(value) is not int or value < 0 for value in tokens.values()) or
                    tokens["prompt_tokens"] + tokens["completion_tokens"] != tokens["total_tokens"]):
                raise ValueError("inconsistent token usage")
            usage.update(tokens)
        record.update(usage=tokens, http_status=response.get("http_status"),
                      finish_reason=response.get("finish_reason"), validation_error=receipt.get("validation_error"))
        if "failure" in response or response.get("finish_reason") != "stop":
            record.update(status="PROVIDER_FAILURE", failure=response.get("failure", "incomplete_response"))
        elif receipt["status"] == "NEEDS_REVIEW":
            validation = revalidate_app_receipt(receipt, database=database, proof=proof, budget_state=budget.path)
            record["capture_sha256"] = validation["capture_sha256"]
            queue.append(refs)
        else:
            _verify_recorded_response(receipt, database, proof, budget.path)
    counts = Counter(row["status"] for row in records)
    return {"version": "app-batch-report-1", "plan_sha256": _sha(_json(plan)), "counts": dict(counts),
            "reserved_usd": str(sum((Decimal(item["usd"]) for item in saved.values()), Decimal(0))),
            "usage": dict(usage), "usage_records": sum(row.get("usage") is not None for row in records),
            "records": records, "worksheet_queue": queue, "training_eligible": False, "gold_eligible": False}
