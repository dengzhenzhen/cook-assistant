"""Run a bounded prefix of a signed App batch plan sequentially. Defaults to offline preflight."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from service.config import get_settings

from recipe_distillation.app_batch import run_app_batch
from recipe_distillation.app_teacher_live import ENDPOINT
from recipe_distillation.cost_ledger import PersistentBudget


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "inputs", "database", "proof", "budget-plan", "run-dir"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--limit", required=True, type=int,
                        help="Cumulative prefix size, including finalized requests on resume. Reuse the same run-dir.")
    parser.add_argument("--allow-paid", action="store_true", help="Actually call the configured App DeepSeek model")
    parser.add_argument("--input-usd-per-million", type=Decimal, required=True)
    parser.add_argument("--output-usd-per-million", type=Decimal, required=True)
    args = parser.parse_args()
    try:
        settings = get_settings()
        if settings.deepseek_base_url + "/chat/completions" != ENDPOINT:
            raise ValueError("official DeepSeek endpoint required")
        plan = json.loads(args.budget_plan.read_bytes())
        if plan["version"] != "t19-budget-plan-1":
            raise ValueError("versioned T19 plan required")
        budget = PersistentBudget(args.run_dir / "budget-state.json", max_calls=plan["max_calls"],
                                  max_usd=plan["max_usd"], max_training_seconds=plan["max_training_seconds"],
                                  price_usd=plan["price_usd"])
        report = run_app_batch(json.loads(args.plan.read_bytes()), args.inputs, args.database, args.proof,
                               settings.deepseek_model, budget, args.input_usd_per_million,
                               args.output_usd_per_million, args.limit, allow_paid=args.allow_paid,
                               api_key=settings.deepseek_api_key.get_secret_value() if args.allow_paid else "")
    except (ValueError, InvalidOperation, KeyError, TypeError, AttributeError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
