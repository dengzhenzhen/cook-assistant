"""Offline T19 reconciliation, scenario and hard budget tools; never dispatches calls."""

import argparse
import json
from pathlib import Path

from recipe_distillation.cost_ledger import (
    PersistentBudget,
    _write,
    project_scenarios,
    reconcile,
    reconcile_training,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    report = sub.add_parser("reconcile")
    report.add_argument("--database", type=Path, required=True)
    report.add_argument("--rate-card", type=Path, required=True)
    report.add_argument("--invoices", type=Path)
    report.add_argument("--budget-state", type=Path)
    report.add_argument("--output", type=Path, required=True)
    replay = sub.add_parser("replay")
    replay.add_argument("--database", type=Path, required=True)
    replay.add_argument("--rate-card", type=Path, required=True)
    replay.add_argument("--invoices", type=Path)
    replay.add_argument("--budget-state", type=Path)
    replay.add_argument("--report", type=Path, required=True)
    scenario = sub.add_parser("scenario")
    scenario.add_argument("--report", type=Path, required=True)
    scenario.add_argument("--database", type=Path, required=True)
    scenario.add_argument("--rate-card", type=Path, required=True)
    scenario.add_argument("--invoices", type=Path)
    scenario.add_argument("--budget-state", type=Path)
    scenario.add_argument("--pilot", type=Path, required=True)
    scenario.add_argument("--assumptions", type=Path, required=True)
    scenario.add_argument("--output", type=Path, required=True)
    budget = sub.add_parser("reserve")
    budget.add_argument("--plan", type=Path, required=True)
    budget.add_argument("--state", type=Path, required=True)
    budget.add_argument("--attempt-id", required=True)
    budget.add_argument("--calls", type=int, default=1)
    budget.add_argument("--training-seconds", default="0")
    budget.add_argument("--usd")
    training = sub.add_parser("training")
    training.add_argument("--final-manifest", type=Path, required=True)
    training.add_argument("--budget-state", type=Path, required=True)
    training.add_argument("--invoice-usd")
    training.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "reconcile":
            value = reconcile(args.database, args.rate_card, args.invoices, args.budget_state)
            _write(args.output, value)
        elif args.action == "replay":
            value = reconcile(args.database, args.rate_card, args.invoices, args.budget_state)
            if json.loads(args.report.read_text()) != value:
                raise ValueError("T19 report or source/rate/invoice snapshot changed")
            value = {"version": value["version"], "status": "REPLAY_MATCH"}
        elif args.action == "scenario":
            report_value = json.loads(args.report.read_text())
            if report_value != reconcile(args.database, args.rate_card, args.invoices,
                                         args.budget_state):
                raise ValueError("T19 scenario report does not replay from current evidence")
            value = project_scenarios(report_value,
                                      json.loads(args.pilot.read_text()),
                                      json.loads(args.assumptions.read_text()))
            _write(args.output, value)
        elif args.action == "training":
            value = reconcile_training(args.final_manifest, args.budget_state, args.invoice_usd)
            _write(args.output, value)
        else:
            plan = json.loads(args.plan.read_text())
            if plan.get("version") != "t19-budget-plan-1":
                raise ValueError("versioned T19 budget plan required")
            value = PersistentBudget(args.state, max_calls=plan.get("max_calls"),
                                     max_usd=plan.get("max_usd"),
                                     max_training_seconds=plan.get("max_training_seconds"),
                                     price_usd=plan.get("price_usd")).reserve(
                                         args.attempt_id, calls=args.calls,
                                         training_seconds=args.training_seconds, usd=args.usd)
        print(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False))
    except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
