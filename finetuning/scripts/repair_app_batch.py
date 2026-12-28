"""Repair a cumulative prefix of finalized App parser failures, once per parent receipt."""

import argparse
import json
from decimal import InvalidOperation
from pathlib import Path

from service.config import get_settings

from recipe_distillation.app_batch_repair import repair_batch
from recipe_distillation.app_teacher_live import ENDPOINT
from recipe_distillation.cost_ledger import PersistentBudget


def _budget(directory: Path, config: Path) -> PersistentBudget:
    plan = json.loads(config.read_bytes())
    if plan["version"] != "t19-budget-plan-1":
        raise ValueError("versioned T19 plan required")
    return PersistentBudget(directory / "budget-state.json", max_calls=plan["max_calls"],
                            max_usd=plan["max_usd"], max_training_seconds=plan["max_training_seconds"],
                            price_usd=plan["price_usd"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "inputs", "database", "proof", "budget-plan", "run-dir",
                "repair-budget-plan", "repair-dir"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--limit", type=int, required=True,
                        help="Cumulative eligible repair count including resumed calls. Preview before paying.")
    parser.add_argument("--allow-paid", action="store_true", help="Send up to the specified repair prefix")
    args = parser.parse_args()
    try:
        settings = get_settings()
        if settings.deepseek_base_url + "/chat/completions" != ENDPOINT:
            raise ValueError("official DeepSeek endpoint required")
        result = repair_batch(
            json.loads(args.plan.read_bytes()), args.inputs, args.database, args.proof,
            _budget(args.run_dir, args.budget_plan), _budget(args.repair_dir, args.repair_budget_plan),
            settings.deepseek_model, args.limit, allow_paid=args.allow_paid,
            api_key=settings.deepseek_api_key.get_secret_value() if args.allow_paid else "",
        )
    except (ValueError, InvalidOperation, KeyError, TypeError, AttributeError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
