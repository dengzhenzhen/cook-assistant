"""T23 Qwen3.5 pilot: reuse all T15 eligibility gates before native text loading."""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from pathlib import Path

from .model_comparison import compare_frozen
from .pilot_runner import TinySmokeConfig, run_pilot
from .pilot_training import PilotConfig, _file_sha, _snapshot, preflight
from .t23_training import (
    load_qwen35_text_tokenizer,
    mask_qwen35_answer,
    verify_qwen35_text_files,
)

T23_PILOT_VERSION = "t23-qwen35-pilot-1.0"
BUDGET_VERSION = "t23-stage2-budget-3"
LEGACY_BUDGET_VERSION = "t23-stage2-budget-2"


def _sha_json(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _comparison_budget(path: Path, *, strict_report: dict, comparison: dict,
                       profile_sha: str, config: PilotConfig) -> dict:
    budget = json.loads(path.read_text(encoding="utf-8"))
    common = {"version", "status", "approved_by", "approved_at", "approval_path",
              "strict_preflight_sha256", "comparison_sha256", "qwen35_profile_sha256",
              "pack_manifest_sha256", "max_trials_per_model"}
    legacy = {"max_runtime_seconds_per_model", "max_spend_usd_per_model"}
    paired = {"routes", "max_trials_per_route", "max_runtime_seconds_per_route",
              "max_spend_usd_per_route", "max_total_runtime_seconds_per_model",
              "max_total_spend_usd_per_model"}
    try:
        approved = datetime.fromisoformat(budget["approved_at"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ValueError("T23 stage-two budget approval time is invalid") from error
    if (budget.get("version") not in {BUDGET_VERSION, LEGACY_BUDGET_VERSION} or
            set(budget) != common | (paired if budget.get("version") == BUDGET_VERSION
                                    else legacy) or
            budget.get("status") != "frozen_before_training" or
            budget.get("approval_path") != str(path.resolve()) or
            not isinstance(budget.get("approved_by"), str) or
            not budget["approved_by"].strip() or approved.tzinfo is None or
            budget.get("strict_preflight_sha256") != _sha_json(strict_report) or
            budget.get("comparison_sha256") != _sha_json(comparison) or
            budget.get("qwen35_profile_sha256") != profile_sha or
            budget.get("pack_manifest_sha256") != strict_report["pack_manifest_sha256"] or
            type(budget.get("max_trials_per_model")) is not int):
        raise ValueError("T23 comparison budget is not frozen for both equal first pilots")
    if budget["version"] == BUDGET_VERSION:
        valid = (budget.get("routes") == ["direct", "layered"] and
                 type(budget.get("max_trials_per_route")) is int and
                 budget["max_trials_per_route"] == 1 and
                 budget["max_trials_per_model"] == 2 and
                 type(budget.get("max_runtime_seconds_per_route")) is int and
                 budget["max_runtime_seconds_per_route"] == config.max_runtime_seconds and
                 type(budget.get("max_spend_usd_per_route")) in (int, float) and
                 math.isfinite(budget["max_spend_usd_per_route"]) and
                 budget["max_spend_usd_per_route"] == config.max_spend_usd and
                 type(budget.get("max_total_runtime_seconds_per_model")) is int and
                 budget["max_total_runtime_seconds_per_model"] ==
                 2 * config.max_runtime_seconds and
                 type(budget.get("max_total_spend_usd_per_model")) in (int, float) and
                 math.isfinite(budget["max_total_spend_usd_per_model"]) and
                 budget["max_total_spend_usd_per_model"] == 2 * config.max_spend_usd)
    else:
        valid = (budget["max_trials_per_model"] == 1 and
                 type(budget.get("max_runtime_seconds_per_model")) is int and
                 budget["max_runtime_seconds_per_model"] == config.max_runtime_seconds and
                 type(budget.get("max_spend_usd_per_model")) in (int, float) and
                 math.isfinite(budget["max_spend_usd_per_model"]) and
                 budget["max_spend_usd_per_model"] == config.max_spend_usd)
    if not valid:
        raise ValueError("T23 comparison budget is not frozen for both equal first pilots")
    return budget


def preflight_qwen35(pack_dirs: dict[str, Path], gold_dir: Path, baseline_dir: Path,
                     model_dir: Path, profile_path: Path, t15_budget: Path,
                     config: PilotConfig, *, strict_tokenizer_dir: Path,
                     strict_environment: Path, strict_config: PilotConfig,
                     strict_profile_path: Path, comparison_baseline_dir: Path,
                     strict_reviews: Path,
                     comparison_reviews: Path, comparison_smoke: Path,
                     comparison_budget: Path) -> dict:
    """Validate shared data, both baselines, 0.8 text assets and equal fixed budget."""
    if config.model_dump() != strict_config.model_dump():
        raise ValueError("T23 first 0.6B and 0.8B pilots need identical config and seed")
    strict = preflight(pack_dirs, gold_dir, baseline_dir, strict_tokenizer_dir,
                       strict_environment, t15_budget, strict_config)
    strict_profile_bytes = strict_profile_path.read_bytes()
    comparison_profile_bytes = profile_path.read_bytes()
    profiles = {
        "strict_0_6b": {**json.loads(strict_profile_bytes),
                       "profile_file_sha256": hashlib.sha256(strict_profile_bytes).hexdigest()},
        "comparison_0_8b": {**json.loads(comparison_profile_bytes),
                             "profile_file_sha256": hashlib.sha256(
                                 comparison_profile_bytes).hexdigest()},
    }
    comparison = compare_frozen(
        gold_dir, {"strict_0_6b": baseline_dir,
                   "comparison_0_8b": comparison_baseline_dir},
        profiles, {"strict_0_6b": strict_tokenizer_dir,
                   "comparison_0_8b": model_dir},
        {"strict_0_6b": strict_reviews, "comparison_0_8b": comparison_reviews},
        comparison_smoke)
    if comparison.get("case_count", 0) < 300 or comparison.get("winner") is not None:
        raise ValueError("T23 frozen two-model baseline is incomplete")
    model = verify_qwen35_text_files(model_dir, profile_path)
    tokenizer, provenance = load_qwen35_text_tokenizer(model_dir, profile_path)
    for route, directory in pack_dirs.items():
        _, rows, manifest_sha = _snapshot(directory)
        if manifest_sha != strict["pack_manifest_sha256"][route]:
            raise ValueError("T23 pack changed after strict T15 preflight")
        for split in ("train", "validation", "test", "challenge"):
            for item in rows[f"{split}.jsonl"]:
                mask_qwen35_answer(tokenizer, item["messages"], config.max_context_tokens)
    budget = _comparison_budget(comparison_budget, strict_report=strict,
                                comparison=comparison, profile_sha=model["profile_sha256"],
                                config=config)
    return {**strict, "pilot_version": T23_PILOT_VERSION,
            "reference_t15_preflight_sha256": _sha_json(strict),
            "model": model, "tokenizer": provenance,
            "baseline_comparison_sha256": _sha_json(comparison),
            "comparison_budget_sha256": _file_sha(comparison_budget),
            "comparison_budget_identity": _sha_json(budget),
            "comparison_budget_version": budget["version"],
            "comparison_max_trials_per_model": budget["max_trials_per_model"],
            "architecture_scope": "PINNED_QWEN35_NATIVE_TEXT_ONLY",
            "readiness": "PRECHECK_ONLY_NO_TRAINING"}


@contextmanager
def _reserve_full_pilot(budget_file: Path, report: dict, target: Path,
                        resume_dir: Path | None, *, route: str | None = None):
    """Reserve one full trial per approval within the shared budget directory."""
    budget_file = budget_file.resolve()
    identity = report["comparison_budget_identity"]
    approved = json.loads(budget_file.read_bytes())
    if approved.get("approval_path") != str(budget_file) or _sha_json(approved) != identity:
        raise ValueError("T23 frozen approval changed or is outside its approved path")
    ledger = budget_file.parent / ".t23-trials"
    ledger.mkdir(exist_ok=True)
    if approved.get("version") == BUDGET_VERSION:
        selected_route = route or report.get("route")
        model = report.get("model", {}).get("repo")
        if (report.get("comparison_budget_version") != BUDGET_VERSION or
                selected_route not in {"direct", "layered"} or
                model not in {"Qwen/Qwen3-0.6B", "Qwen/Qwen3.5-0.8B"}):
            raise ValueError("T23 frozen route and model trial are not bound")
        model_tag = "0.6b" if model == "Qwen/Qwen3-0.6B" else "0.8b"
        receipt = ledger / f"{identity}-{model_tag}-{selected_route}.json"
        binding = {"target": str(target.resolve()), "preflight_sha256": _sha_json(report),
                   "route": selected_route, "model": model}
    elif approved.get("version") == LEGACY_BUDGET_VERSION:
        receipt = ledger / f"{identity}-0.8b.json"
        binding = {"target": str(target.resolve()), "preflight_sha256": _sha_json(report)}
    else:
        raise ValueError("T23 unknown frozen budget version")
    with receipt.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("T23 approved full pilot is already running") from error
        if resume_dir is None:
            if receipt.exists():
                raise ValueError("T23 approved full-pilot trial is already reserved")
            with receipt.open("x", encoding="utf-8") as handle:
                json.dump(binding, handle, sort_keys=True)
        elif not receipt.is_file() or json.loads(receipt.read_text()) != binding:
            raise ValueError("T23 checkpoint does not match the approved full-pilot trial")
        yield


def run_qwen35_pilot(*, pack_dirs: dict[str, Path], gold_dir: Path,
                     strict_baseline_dir: Path, comparison_baseline_dir: Path,
                     model_dir: Path, profile_path: Path, strict_profile_path: Path,
                     strict_tokenizer_dir: Path, strict_environment: Path,
                     t15_budget: Path, comparison_budget: Path, strict_config: PilotConfig,
                     config: PilotConfig, strict_reviews: Path, comparison_reviews: Path,
                     comparison_smoke: Path, route: str, output_root: Path, version: str,
                     resume_dir: Path | None = None, smoke: TinySmokeConfig | None = None,
                     prior_smoke_manifest: Path | None = None) -> dict:
    """The shared T15 runner owns masking, checkpoint, budget and adapter reload."""
    checked = partial(preflight_qwen35, strict_tokenizer_dir=strict_tokenizer_dir,
                      strict_environment=strict_environment, strict_config=strict_config,
                      strict_profile_path=strict_profile_path,
                      comparison_baseline_dir=comparison_baseline_dir,
                      strict_reviews=strict_reviews,
                      comparison_reviews=comparison_reviews,
                      comparison_smoke=comparison_smoke, comparison_budget=comparison_budget)
    return run_pilot(pack_dirs=pack_dirs, gold_dir=gold_dir,
                     baseline_dir=strict_baseline_dir, tokenizer_dir=model_dir,
                     environment=profile_path, budget_file=t15_budget, config=config,
                     route=route, output_root=output_root, version=version,
                     resume_dir=resume_dir, smoke=smoke,
                     prior_smoke_manifest=prior_smoke_manifest,
                     preflight_fn=checked, tokenizer_loader=load_qwen35_text_tokenizer,
                     mask_fn=mask_qwen35_answer,
                     execution_guard=(partial(_reserve_full_pilot, comparison_budget, route=route)
                                      if smoke is None else None))


def _strict_t23_preflight(pack_dirs: dict[str, Path], gold_dir: Path,
                          strict_baseline_dir: Path, strict_tokenizer_dir: Path,
                          strict_environment: Path, t15_budget: Path,
                          strict_config: PilotConfig, *, comparison_baseline_dir: Path,
                          comparison_model_dir: Path, comparison_profile_path: Path,
                          strict_profile_path: Path, strict_reviews: Path,
                          comparison_reviews: Path, comparison_smoke: Path,
                          comparison_budget: Path) -> dict:
    comparison_report = preflight_qwen35(
        pack_dirs, gold_dir, strict_baseline_dir, comparison_model_dir,
        comparison_profile_path, t15_budget, strict_config,
        strict_tokenizer_dir=strict_tokenizer_dir, strict_environment=strict_environment,
        strict_config=strict_config, strict_profile_path=strict_profile_path,
        comparison_baseline_dir=comparison_baseline_dir, strict_reviews=strict_reviews,
        comparison_reviews=comparison_reviews, comparison_smoke=comparison_smoke,
        comparison_budget=comparison_budget)
    if comparison_report["comparison_budget_version"] != BUDGET_VERSION:
        raise ValueError("T23 paired pilots need one frozen two-route approval")
    strict = preflight(pack_dirs, gold_dir, strict_baseline_dir, strict_tokenizer_dir,
                       strict_environment, t15_budget, strict_config)
    if _sha_json(strict) != comparison_report["reference_t15_preflight_sha256"]:
        raise ValueError("T23 strict pilot inputs changed during comparison preflight")
    return {**strict, "comparison_budget_identity": comparison_report[
                "comparison_budget_identity"],
            "comparison_budget_version": BUDGET_VERSION,
            "comparison_budget_sha256": comparison_report["comparison_budget_sha256"],
            "baseline_comparison_sha256": comparison_report[
                "baseline_comparison_sha256"],
            "t23_pair_scope": "PINNED_0_6B_ROUTE_IN_SAME_APPROVAL"}


def run_t23_strict_pilot(*, pack_dirs: dict[str, Path], gold_dir: Path,
                         strict_baseline_dir: Path, comparison_baseline_dir: Path,
                         strict_tokenizer_dir: Path, strict_environment: Path,
                         comparison_model_dir: Path, comparison_profile_path: Path,
                         strict_profile_path: Path, strict_reviews: Path,
                         comparison_reviews: Path, comparison_smoke: Path,
                         t15_budget: Path, comparison_budget: Path,
                         config: PilotConfig, route: str, output_root: Path,
                         version: str, resume_dir: Path | None = None,
                         smoke: TinySmokeConfig | None = None,
                         prior_smoke_manifest: Path | None = None) -> dict:
    """Use T15 strict architecture under the same two-model/two-route approval."""
    checked = partial(_strict_t23_preflight,
                      comparison_baseline_dir=comparison_baseline_dir,
                      comparison_model_dir=comparison_model_dir,
                      comparison_profile_path=comparison_profile_path,
                      strict_profile_path=strict_profile_path,
                      strict_reviews=strict_reviews,
                      comparison_reviews=comparison_reviews,
                      comparison_smoke=comparison_smoke,
                      comparison_budget=comparison_budget)
    return run_pilot(pack_dirs=pack_dirs, gold_dir=gold_dir,
                     baseline_dir=strict_baseline_dir, tokenizer_dir=strict_tokenizer_dir,
                     environment=strict_environment, budget_file=t15_budget,
                     config=config, route=route, output_root=output_root,
                     version=version, resume_dir=resume_dir, smoke=smoke,
                     prior_smoke_manifest=prior_smoke_manifest, preflight_fn=checked,
                     execution_guard=(partial(_reserve_full_pilot, comparison_budget, route=route)
                                      if smoke is None else None))
