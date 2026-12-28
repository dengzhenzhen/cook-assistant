"""Offline plan for distinct, signed App text teacher requests."""

import json
from decimal import Decimal
from pathlib import Path

from .app_exclusions import _components, _signed_rows, _source_keys, exclusion_manifest
from .app_teacher import _sha
from .app_teacher_live import _json, _verify_recorded_response, collect
from .cost_ledger import PersistentBudget


def _select(signed: dict, excluded: set[str]) -> tuple[list[dict], dict]:
    # Keep old-version keys in the graph so a renamed family cannot evade a holdout.
    families = {}
    for row in signed.values():
        family = families.setdefault(row["family_id"], {"keys": set(), "rows": []})
        binding = {"source": {"source_id": row["source_id"], "version": row["source_version"]},
                   "raw_source_sha256": row["raw_hash"], "clean_source_sha256": row["clean_hash"]}
        family["keys"].update(_source_keys(binding, signed))
        family["rows"].append(row)
    latest = {key: max(value["rows"], key=lambda r: (r["source_version"], r["source_id"]))
              for key, value in families.items()}
    selected = []
    blocked = duplicates = 0
    for component in _components({key: value["keys"] for key, value in families.items()}):
        members = component["receipts"]
        if excluded.intersection(component["exclusion_keys"]):
            blocked += len(members)
            continue
        duplicates += len(members) - 1
        selected.append(min((latest[key] for key in members), key=lambda r: (r["raw_hash"], r["source_id"])))
    return sorted(selected, key=lambda r: (r["raw_hash"], r["source_id"])), {
        "signed_versions": len(signed), "signed_families": len(families),
        "older_versions": len(signed) - len(families), "excluded_families": blocked,
        "duplicate_families": duplicates,
    }


def plan_app_batch(inputs: Path, database: Path, proof: Path, model: str, budget: PersistentBudget,
                   input_rate: Decimal, output_rate: Decimal) -> dict:
    exclusions = exclusion_manifest(inputs, database, proof)
    excluded = {key for group in exclusions["components"] for key in group["exclusion_keys"]}
    signed = _signed_rows(proof)
    rows, counts = _select(signed, excluded)
    requests, cases = set(), []
    total = Decimal(0)
    for row in rows:
        preview = collect(database, proof, row["source_id"], row["source_version"], model,
                          budget.path, budget=budget, allow_paid=False, api_key="",
                          input_usd_per_million=input_rate, output_usd_per_million=output_rate)
        request = preview["request_sha256"]
        if request in requests or "request:" + request in excluded:
            raise ValueError("preflight found an already selected or excluded App request")
        requests.add(request)
        total += Decimal(preview["reserved_usd"])
        cases.append({key: row[key] for key in ("source_id", "source_version", "family_id",
                                               "raw_hash", "clean_hash", "normalized_hash")} |
                     {key: preview[key] for key in ("request_sha256", "attempt_id", "reserved_usd")})
    return {
        "version": "app-text-batch-plan-1", "status": "PREPARED_OFFLINE",
        "model": model, "input_mode": "extract_text", "proof_sha256": exclusions["proof_sha256"],
        "exclusions_sha256": _sha(_json(exclusions)), "counts": {**counts, "planned": len(cases)},
        "input_usd_per_million": str(input_rate), "output_usd_per_million": str(output_rate),
        "total_reservation_usd": str(total), "cases": cases,
        "within_new_budget": len(cases) <= budget.max_calls and total <= Decimal(str(budget.max_usd)),
        "training_eligible": False, "provider_calls": 0,
    }


def run_app_batch(plan: dict, inputs: Path, database: Path, proof: Path, model: str,
                  budget: PersistentBudget, input_rate: Decimal, output_rate: Decimal, limit: int,
                  *, allow_paid: bool, api_key: str) -> dict:
    """Dispatch only the requested prefix. A reserved or failed call must never be retried."""
    expected = plan_app_batch(inputs, database, proof, model, budget, input_rate, output_rate)
    if _json(expected) != _json(plan):
        raise ValueError("batch plan changed; rebuild from signed sources and finalized exclusions")
    if type(limit) is not int or not 1 <= limit <= len(plan["cases"]):
        raise ValueError("limit must select a nonempty prefix of the verified batch")
    cases = plan["cases"][:limit]
    reservation = sum(Decimal(case["reserved_usd"]) for case in cases)
    if limit > budget.max_calls or reservation > Decimal(str(budget.max_usd)):
        raise ValueError("requested batch prefix exceeds hard budget")
    report = {"version": "app-text-batch-run-1", "status": "PREPARED_OFFLINE",
              "plan_sha256": _sha(_json(plan)), "limit": limit, "prefix_reservation_usd": str(reservation),
              "provider_calls": 0, "resumed": 0, "needs_review": 0, "rejected": 0,
              "training_eligible": False}
    state = json.loads(budget.path.read_bytes()) if budget.path.exists() else {"reservations": {}}
    reservations = state["reservations"]
    if set(reservations) - {case["attempt_id"] for case in cases}:
        raise ValueError("existing reservations fall outside the selected batch prefix")
    pending = []
    for case in cases:
        output = budget.path.parent / (case["attempt_id"] + ".json")
        if not output.exists():
            if case["attempt_id"] in reservations:
                raise ValueError("reserved batch request has no receipt; reconcile before continuing")
            pending.append((case, output))
            continue
        receipt = json.loads(output.read_bytes())
        if receipt["attempt_id"] != case["attempt_id"] or receipt["reserved_usd"] != case["reserved_usd"]:
            raise ValueError("batch output does not match the expected request")
        _verify_recorded_response(receipt, database, proof, budget.path)
        report["resumed"] += 1
        report[receipt["status"].lower()] += 1
    if not allow_paid:
        return report
    for case, output in pending:
        receipt = collect(database, proof, case["source_id"], case["source_version"], model, output,
                          budget=budget, allow_paid=True, api_key=api_key, input_usd_per_million=input_rate,
                          output_usd_per_million=output_rate, expected_attempt_id=case["attempt_id"])
        report["provider_calls"] += 1
        response = receipt["response"]
        if "failure" in response or response.get("finish_reason") != "stop":
            raise ValueError(f"provider returned an incomplete or failed response; inspect {output.name}")
        report[receipt["status"].lower()] += 1
    report["status"] = "PREFIX_RECORDED"
    return report
