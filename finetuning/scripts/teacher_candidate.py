"""Run one T08 candidate with an explicit Mock fixture or gated real teacher."""

import argparse
import json
import os
from dataclasses import replace
from pathlib import Path

import httpx

from recipe_distillation.collection import CallBudget
from recipe_distillation.cost_ledger import PersistentBudget
from recipe_distillation.data_store import DataStore
from recipe_distillation.teacher import (
    TeacherClient,
    TeacherConfig,
    TeacherPipeline,
    worst_case_call_cost,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--ollama-host", help="Explicit Ollama origin; overrides config only for Ollama")
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--source-version", type=int, default=1)
    parser.add_argument("--mock-answer-file", type=Path,
                        help="Self-authored T07 pair; explicitly SIMULATED")
    parser.add_argument("--calibration-manifest", type=Path)
    parser.add_argument("--allow-paid", action="store_true")
    parser.add_argument("--max-calls", type=int, default=0)
    parser.add_argument("--max-cost-usd", type=float, default=0)
    parser.add_argument("--t19-plan", type=Path)
    parser.add_argument("--t19-state", type=Path)
    args = parser.parse_args()
    config = TeacherConfig(**json.loads(args.config.read_text(encoding="utf-8")))
    if args.ollama_host:
        if config.provider != "ollama":
            parser.error("--ollama-host requires Ollama provider")
        config = replace(config, local_base_url=args.ollama_host)
    config.validate()
    simulated = args.mock_answer_file is not None
    try:
        persistent = None
        if not simulated:
            if args.t19_plan is None or args.t19_state is None:
                raise ValueError("live teacher requires T19 plan and hot state paths")
            plan = json.loads(args.t19_plan.read_text())
            if plan.get("version") != "t19-budget-plan-1":
                raise ValueError("versioned T19 plan required")
            persistent = PersistentBudget(args.t19_state, max_calls=plan.get("max_calls"),
                                          max_usd=plan.get("max_usd"),
                                          max_training_seconds=plan.get("max_training_seconds"),
                                          price_usd=plan.get("price_usd"))
        budget = CallBudget(args.max_calls, args.max_cost_usd, args.allow_paid,
                            simulated=simulated, price_per_call_usd=(
                                0 if simulated else float(plan["price_usd"])
                                if config.provider in {"local", "ollama"} else worst_case_call_cost(config)
                            ), persistent_budget=persistent)
    except (ValueError, OSError, json.JSONDecodeError) as error:
        parser.error(str(error))
    store = DataStore(args.database)
    client = None
    try:
        transport = None
        if simulated:
            fixture = json.loads(args.mock_answer_file.read_text(encoding="utf-8"))
            source = store.connection.execute(
                "SELECT raw_text,license_basis FROM sources WHERE source_id=? AND version=?",
                (args.source_id, args.source_version),
            ).fetchone()
            if source is None or fixture.get("source_text") != source["raw_text"]:
                parser.error("mock fixture source_text must exactly match stored source")
            if "self-authored" not in source["license_basis"].lower():
                parser.error("mock teacher requires a self-authored source fixture")
            answer = fixture.get(config.route)
            if not isinstance(answer, dict):
                parser.error("mock fixture lacks the configured T07 route")
            def simulated_handler(request):
                if config.provider == "ollama":
                    if request.url.path == "/api/tags":
                        return httpx.Response(200, json={"models": [{"name": config.model,
                                                                         "digest": config.model_digest}]})
                    return httpx.Response(200, json={
                        "model": config.model, "done_reason": "stop",
                        "message": {"content": json.dumps(answer, ensure_ascii=False)},
                        "prompt_eval_count": 0, "eval_count": 0,
                    })
                return httpx.Response(200, json={
                    "model": config.model, "choices": [{"finish_reason": "stop", "message": {
                        "content": json.dumps(answer, ensure_ascii=False),
                    }}], "usage": {"prompt_tokens": 0, "completion_tokens": 0},
                })

            transport = httpx.MockTransport(simulated_handler)
        api_key = None
        if config.provider == "deepseek" and not simulated:
            api_key = os.environ.get("COOK_DEEPSEEK_API_KEY", "").strip()
            if not api_key:
                parser.error("COOK_DEEPSEEK_API_KEY environment variable is required")
        client = TeacherClient(config, transport=transport, api_key=api_key)
        result = TeacherPipeline(store, client, budget, args.calibration_manifest).run(
            args.source_id, args.source_version,
        )
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0 if result["status"] in {"candidate", "candidate_cached"} else 1
    finally:
        if client is not None:
            client.close()
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
