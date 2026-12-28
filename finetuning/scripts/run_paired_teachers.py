"""Prepare or explicitly execute a hash-pinned 100-case teacher comparison."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from recipe_distillation.collection import CallBudget
from recipe_distillation.cost_ledger import PersistentBudget
from recipe_distillation.data_store import DataStore
from recipe_distillation.paired_experiment import (
    PairedRun,
    load_pinned_plan,
    verify_calibrated_cases,
    verify_database_cases,
)
from recipe_distillation.teacher import (
    TeacherClient,
    TeacherConfig,
    TeacherPipeline,
    worst_case_call_cost,
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _specs(path: Path) -> tuple[dict, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != "t08-paired-provider-specs-1" or len(data.get("providers", [])) != 2:
        raise ValueError("two versioned provider specs required")
    pins, full = {}, {}
    for item in data["providers"]:
        name = item["name"]
        if name in pins:
            raise ValueError("duplicate paired provider")
        config_path = Path(item["config"])
        budget_path = Path(item["t19_plan"])
        proof_path = Path(item["calibration_proof"])
        state_path = Path(item["t19_state"])
        config = TeacherConfig(**json.loads(config_path.read_text(encoding="utf-8")))
        config.validate()
        if config.provider != name:
            raise ValueError("provider name differs from teacher config")
        budget_plan = json.loads(budget_path.read_text(encoding="utf-8"))
        if budget_plan.get("version") != "t19-budget-plan-1":
            raise ValueError("versioned T19 budget plan required")
        pins[name] = {"provider": name, "config_sha256": _sha(config_path),
                      "t19_plan_sha256": _sha(budget_path),
                      "calibration_proof_sha256": _sha(proof_path),
                      "t19_state_path": str(state_path.resolve())}
        full[name] = (config, budget_plan, proof_path, state_path)
    if set(pins) not in ({"deepseek", "ollama"}, {"deepseek", "local"}):
        raise ValueError("pair requires DeepSeek and one local teacher")
    if len({pin["t19_state_path"] for pin in pins.values()}) != 2:
        raise ValueError("each provider needs a separate budget state")
    return pins, full


def _executor(store: DataStore, pipeline: TeacherPipeline):
    def execute(case: dict) -> dict:
        before = store.connection.execute(
            "SELECT COALESCE(MAX(id),0) FROM teacher_attempts"
        ).fetchone()[0]
        result = pipeline.run(case["source_id"], case["source_version"])
        rows = store.connection.execute(
            "SELECT latency_ms,usage_json,estimated_cost_usd FROM teacher_attempts "
            "WHERE task_id=? AND id>? ORDER BY id", (result["task_id"], before),
        ).fetchall()
        usages = [json.loads(row["usage_json"]) for row in rows if row["usage_json"]]
        status = result["status"] if result["status"] in {"candidate", "candidate_cached"} else "rejected"
        if "budget_exhausted" in result.get("errors", []):
            status = "blocked"
        return {"status": status, "task_id": result["task_id"],
                "reason": ",".join(result.get("errors", []))[:200] or None,
                "latency_ms": round(sum(row["latency_ms"] for row in rows), 3),
                "input_tokens": sum(usage.get("prompt_tokens", 0) for usage in usages),
                "output_tokens": sum(usage.get("completion_tokens", 0) for usage in usages),
                "estimated_cost_usd": round(sum(row["estimated_cost_usd"] for row in rows), 9)}
    return execute


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--proof", type=Path, required=True)
    parser.add_argument("--clean", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--provider-specs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--execute", action="store_true",
                        help="Explicitly enable live teacher calls after calibration and budget checks")
    parser.add_argument("--provider", choices=("both", "deepseek", "local", "ollama"),
                        default="both", help="Run one leg now or both legs; default: both")
    parser.add_argument("--allow-paid", action="store_true")
    args = parser.parse_args()
    plan = load_pinned_plan(args.plan, args.proof, args.clean)
    pins, full = _specs(args.provider_specs)
    selected = set(full) if args.provider == "both" else {args.provider}
    if not selected <= set(full):
        parser.error("selected provider is absent from the pinned pair")
    if any(pin["calibration_proof_sha256"] != plan["proof_sha256"] for pin in pins.values()):
        raise ValueError("each provider must use the paired plan calibration proof")
    store = DataStore(args.database)
    clients = []
    try:
        verify_database_cases(store, plan)
        for _name, (_config, _budget_plan, proof_path, _state_path) in full.items():
            verify_calibrated_cases(store, plan, proof_path)
        run = PairedRun(args.output, plan, _sha(args.plan), pins)
        if not args.execute:
            result = run.prepare()
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
            return 0
        if "deepseek" in selected and not args.allow_paid:
            parser.error("DeepSeek execution requires --allow-paid and a positive T19 budget")
        key = None
        if "deepseek" in selected:
            key = os.environ.get("COOK_DEEPSEEK_API_KEY", "").strip()
            if not key:
                parser.error("COOK_DEEPSEEK_API_KEY environment variable is required")
        executors = {}
        for name in sorted(selected):
            config, budget_plan, proof_path, state_path = full[name]
            persistent = PersistentBudget(
                state_path, max_calls=budget_plan["max_calls"],
                max_usd=budget_plan["max_usd"],
                max_training_seconds=budget_plan["max_training_seconds"],
                price_usd=budget_plan["price_usd"],
            )
            unit_price = (worst_case_call_cost(config) if name == "deepseek" else
                          float(budget_plan["price_usd"]))
            # CallBudget's live switch is internal here; the CLI paid switch
            # remains mandatory only for the DeepSeek leg.
            budget = CallBudget(
                budget_plan["max_calls"], float(budget_plan["max_usd"]), True,
                price_per_call_usd=unit_price, persistent_budget=persistent,
            )
            client = TeacherClient(config, api_key=key if name == "deepseek" else None)
            clients.append(client)
            pipeline = TeacherPipeline(store, client, budget, proof_path)
            executors[name] = _executor(store, pipeline)
        result = run.run(executors)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    finally:
        for client in clients:
            client.close()
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
