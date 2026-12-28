"""Plan one signed App text request per distinct family, excluding finalized receipt chains."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from recipe_distillation.app_batch import plan_app_batch
from recipe_distillation.cost_ledger import PersistentBudget


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True,
                        help="Existing receipt chain paths in the app_exclusions.py input format")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--proof", type=Path, required=True)
    parser.add_argument("--budget-plan", type=Path, required=True,
                        help="Fresh T19 plan for comparison only. No ledger is opened or reserved.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--input-usd-per-million", type=Decimal, required=True)
    parser.add_argument("--output-usd-per-million", type=Decimal, required=True)
    args = parser.parse_args()
    try:
        plan = json.loads(args.budget_plan.read_bytes())
        if plan["version"] != "t19-budget-plan-1":
            raise ValueError("versioned T19 plan required")
        budget = PersistentBudget(args.budget_plan.with_suffix(".preview-only"), max_calls=plan["max_calls"],
                                  max_usd=plan["max_usd"], max_training_seconds=plan["max_training_seconds"],
                                  price_usd=plan["price_usd"])
        report = plan_app_batch(args.inputs, args.database, args.proof, args.model, budget,
                                args.input_usd_per_million, args.output_usd_per_million)
    except (ValueError, InvalidOperation, KeyError, TypeError, AttributeError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
