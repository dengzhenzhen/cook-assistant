"""Import licensed originals or run explicitly budgeted DeepSeek collection."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from recipe_distillation.collection import CallBudget, Collector, DeepSeekClient, import_manifest
from recipe_distillation.cost_ledger import PersistentBudget
from recipe_distillation.data_store import DataStore


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    imported = commands.add_parser("import", help="Import licensed JSONL originals without API calls")
    imported.add_argument("manifest", type=Path)
    prose = commands.add_parser("import-prose", help="Import annotated Wikisource sections into a candidate database")
    prose.add_argument("manifest", type=Path)
    live = commands.add_parser("deepseek", help="Use paid Search/Fetch with explicit limits")
    live.add_argument("--seed-id", required=True)
    live.add_argument("--dish-name", required=True)
    live.add_argument("--license-basis", required=True)
    live.add_argument("--allow-paid", action="store_true")
    live.add_argument("--max-calls", type=int, default=0)
    live.add_argument("--max-cost-usd", type=float, default=0)
    live.add_argument("--t19-plan", type=Path)
    live.add_argument("--t19-state", type=Path)
    live.add_argument("--desired", type=int, choices=(2, 3), default=2)
    args = parser.parse_args()
    if args.command == "deepseek":
        try:
            budget = CallBudget(args.max_calls, args.max_cost_usd, args.allow_paid)
            key = os.environ.get("COOK_DEEPSEEK_API_KEY", "").strip()
            if not key:
                raise ValueError("COOK_DEEPSEEK_API_KEY environment variable is required")
            if args.t19_plan is None or args.t19_state is None:
                raise ValueError("live collection requires T19 plan and hot state paths")
            plan = json.loads(args.t19_plan.read_text())
            if plan.get("version") != "t19-budget-plan-1":
                raise ValueError("versioned T19 plan required")
            persistent = PersistentBudget(args.t19_state, max_calls=plan.get("max_calls"),
                                          max_usd=plan.get("max_usd"),
                                          max_training_seconds=plan.get("max_training_seconds"),
                                          price_usd=plan.get("price_usd"))
            budget.persistent_budget = persistent
        except (ValueError, OSError, json.JSONDecodeError) as error:
            parser.error(str(error))
    store = DataStore(args.database)
    try:
        if args.command in {"import", "import-prose"}:
            result = import_manifest(store, args.manifest, prose=args.command == "import-prose")
        else:
            client = DeepSeekClient(key)
            try:
                result = Collector(store, client, budget, args.license_basis).collect(
                    args.seed_id, args.dish_name, args.desired,
                )
            finally:
                client.close()
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0 if result.get("status", "succeeded") == "succeeded" and not result.get("errors") else 1
    except ValueError as error:
        parser.error(str(error))
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
