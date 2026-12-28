"""Verify a batch snapshot without network access and emit a JSON report with worksheet_queue paths."""

import argparse
import json
from decimal import InvalidOperation
from pathlib import Path

from recipe_distillation.app_batch_report import batch_report
from recipe_distillation.cost_ledger import PersistentBudget


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "inputs", "database", "proof", "budget-plan", "run-dir"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    try:
        plan = json.loads(args.budget_plan.read_bytes())
        if plan["version"] != "t19-budget-plan-1":
            raise ValueError("versioned T19 plan required")
        budget = PersistentBudget(args.run_dir / "budget-state.json", max_calls=plan["max_calls"],
                                  max_usd=plan["max_usd"], max_training_seconds=plan["max_training_seconds"],
                                  price_usd=plan["price_usd"])
        report = batch_report(json.loads(args.plan.read_bytes()), args.inputs, args.database, args.proof, budget)
    except (ValueError, InvalidOperation, KeyError, TypeError, AttributeError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
