"""T23 stage-one frozen baseline comparison; never runs or selects a model."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

from .evaluation import EVALUATION_VERSION, summarize
from .metrics_provenance import rules_provenance
from .source_support import audit_source_support, read_reviews
from .split_pack import _gold_snapshot
from .training_protocol import messages

COMPARISON_VERSION = "t23-base-1.0"
MODELS = {"strict_0_6b": "Qwen/Qwen3-0.6B", "comparison_0_8b": "Qwen/Qwen3.5-0.8B"}
ROUTES = ("direct", "layered")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_sha(value: object) -> str:
    return _sha(json.dumps(value, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode())


def _snapshot(directory: Path, gold_sha: str, gold_version: str,
              expected_model: str, expected_revision: str) -> tuple[dict, dict, str]:
    manifest_bytes = (directory / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get("rules_provenance") != rules_provenance():
        raise ValueError("T23 baseline uses absent or stale T12 scoring rules")
    config = manifest["config"]
    if (manifest.get("evaluation_version") != EVALUATION_VERSION or
            manifest.get("gold_manifest_sha256") != gold_sha or
            manifest.get("gold_version") != gold_version or
            manifest.get("case_count", 0) < 300 or
            manifest.get("same_case_ids_and_decoding") is not True or
            config.get("model") != expected_model or
            config.get("model_revision") != expected_revision or
            config.get("input_policy") != "request_only_base"):
        raise ValueError("T23 baseline is not the pinned request-only frozen Gold run")
    rows = {}
    for route in ROUTES:
        name = f"{route}.jsonl"
        info = manifest["files"][name]
        data = (directory / name).read_bytes()
        if _sha(data) != info["sha256"]:
            raise ValueError("T23 baseline file hash mismatch")
        rows[route] = [json.loads(line) for line in data.splitlines() if line]
        if any(row.get("rules_sha256") != manifest["rules_provenance"]["sha256"]
               for row in rows[route]):
            raise ValueError("T23 baseline rows use a different scoring implementation")
        if len(rows[route]) != info["count"] or len(rows[route]) != manifest["case_count"]:
            raise ValueError("T23 baseline file count mismatch")
    paired_data = (directory / "paired.jsonl").read_bytes()
    paired_info = manifest["files"]["paired.jsonl"]
    if (_sha(paired_data) != paired_info["sha256"] or
            len([line for line in paired_data.splitlines() if line]) != paired_info["count"]):
        raise ValueError("T23 baseline route-pair file mismatch")
    return manifest, rows, _sha(manifest_bytes)


def _case_ids(gold: list[dict]) -> list[str]:
    # T12 uses this exact source-bound identity, not request hash alone.
    return [_sha(json.dumps({"request": item["request_sha256"], "source": item.get("source")},
                            sort_keys=True).encode()) for item in gold]


def _checked_rows(rows: dict, gold: list[dict]) -> None:
    expected = _case_ids(gold)
    for route in ROUTES:
        current = rows[route]
        if ([item["request_id"] for item in current] != expected or
                any(item["route"] != route or item["gold"] != reference["final"] or
                    item["mode"] != reference["request"]["mode"] or
                    item["input_policy"] != "request_only_base" or
                    item["source_text"] != (reference["request"]["text"] if
                    reference["request"]["mode"] == "extract_text" else None)
                    for item, reference in zip(current, gold))):
            raise ValueError("T23 baseline rows differ from frozen Gold cases or model input")


def _output_kind(row: dict) -> str:
    if row.get("runner_error"):
        return "runner_failure"
    if row.get("final_recipe") is not None and row["final_result"]["status"] == "success":
        return "accepted_recipe"
    if row["final_result"]["status"] == "insufficient_information":
        return "insufficient_information"
    return "other_failure"


def _token_length(tokenizer, chat: list[dict], *, thinking_kwarg: bool) -> int:
    kwargs = {"tokenize": True, "add_generation_prompt": True}
    if thinking_kwarg:
        kwargs["enable_thinking"] = False
    result = tokenizer.apply_chat_template(chat, **kwargs)
    if isinstance(result, Mapping):
        result = result.get("input_ids")
    if not isinstance(result, list) or not all(type(token) is int for token in result):
        raise ValueError("T23 tokenizer did not return token IDs")
    return len(result)


def _verified_execution(model: str, profile: dict, manifest: dict, rows: dict,
                        gold: list[dict], tokenizer) -> None:
    """Require provenance of the actual model input, not just a length estimate."""
    execution = manifest.get("execution")
    expected_policy = ("qwen3_enable_thinking_false" if model == "strict_0_6b"
                       else "qwen3_5_default_text_template")
    expected_class = ("Qwen3ForCausalLM" if model == "strict_0_6b"
                      else "Qwen3_5ForCausalLM")
    from .native_baseline import native_input

    native_file = Path(__file__).with_name("native_baseline.py")
    if (not isinstance(execution, dict) or
            execution.get("status") != "VERIFIED_NATIVE_TEXT_EXECUTION" or
            execution.get("backend") != "transformers_native_text" or
            execution.get("timeout_policy") != "per_case_fork_kill" or
            execution.get("model") != MODELS[model] or
            execution.get("revision") != profile["revision"] or
            execution.get("profile_sha256") != _json_sha(profile) or
            execution.get("runner_sha256") != _sha(native_file.read_bytes()) or
            execution.get("template_policy") != expected_policy or
            execution.get("text_class") != expected_class or
            execution.get("tokenizer_config_sha256") != profile["tokenizer_config_sha256"] or
            execution.get("chat_template_sha256") != profile["chat_template_sha256"]):
        raise ValueError(f"T23 {model} baseline non-thinking execution is NOT_VERIFIED")
    for route in ROUTES:
        for reference, row in zip(gold, rows[route]):
            if row.get("runner_error") == "timeout":
                continue
            chat = messages(reference["request"], row["source_text"], route)
            _, expected_evidence = native_input(tokenizer, chat, model=MODELS[model])
            if row.get("execution") != expected_evidence:
                raise ValueError("T23 actual model input/token evidence differs from baseline")


def compare_rows(gold: list[dict], runs: dict[str, dict[str, list[dict]]],
                 tokenizers: dict[str, object], profiles: dict[str, dict],
                 *, dataset_version: str) -> dict:
    """Score exactly paired source-bound cases; caller must verify frozen files first."""
    if set(runs) != set(MODELS) or set(tokenizers) != set(MODELS):
        raise ValueError("T23 needs both pinned model runs and tokenizers")
    for model in MODELS:
        _checked_rows(runs[model], gold)
    cases = []
    for route in ROUTES:
        for index, reference in enumerate(gold):
            entry = {"case_id": _case_ids([reference])[0], "route": route,
                     "mode": reference["request"]["mode"], "strata": reference["strata"],
                     "models": {}}
            for model in MODELS:
                row = runs[model][route][index]
                profile = profiles[model]
                prompt = messages(reference["request"], row["source_text"], route)
                length = _token_length(tokenizers[model], prompt,
                                       thinking_kwarg=profile["template_enable_thinking_false"])
                usage = row.get("usage")
                content = row.get("raw_content")
                output_length = (len(tokenizers[model](content, add_special_tokens=False)["input_ids"])
                                 if isinstance(content, str) else None)
                finish_reason = row.get("finish_reason")
                output_truncated = (finish_reason == "length" if finish_reason is not None else None)
                entry["models"][model] = {
                    "prompt_tokens_local": length,
                    "prompt_fits": length <= profile["max_prompt_tokens"],
                    "output_tokens_local": output_length,
                    "finish_reason": finish_reason,
                    "output_truncated": output_truncated,
                    "provider_input_tokens": usage.get("prompt_tokens") if isinstance(usage, dict) else None,
                    "provider_output_tokens": usage.get("completion_tokens") if isinstance(usage, dict) else None,
                    "latency_ms": row.get("latency_ms"), "kind": _output_kind(row),
                    "runner_error": row.get("runner_error"), "validation_error": row.get("validation_error"),
                    "raw_content_sha256": _sha(row["raw_content"].encode()) if isinstance(
                        row.get("raw_content"), str) else None}
            fits = [entry["models"][model]["prompt_fits"] for model in MODELS]
            entry["length_bucket"] = ("both_fit" if all(fits) else "neither_fit" if not any(fits)
                                      else "strict_0_6b_only" if fits[0] else "comparison_0_8b_only")
            cases.append(entry)
    summaries = {model: {route: summarize(runs[model][route], dataset_version=dataset_version,
                                            config=profiles[model]) for route in ROUTES}
                 for model in MODELS}
    return {"comparison_version": COMPARISON_VERSION, "dataset_version": dataset_version,
            "case_count": len(gold), "paired_case_routes": len(cases),
            "length_buckets": {bucket: sum(item["length_bucket"] == bucket for item in cases)
                               for bucket in ("both_fit", "strict_0_6b_only",
                                              "comparison_0_8b_only", "neither_fit")},
            "output_truncation": {model: {
                "truncated": sum(item["models"][model]["output_truncated"] is True for item in cases),
                "not_truncated": sum(item["models"][model]["output_truncated"] is False for item in cases),
                "unknown": sum(item["models"][model]["output_truncated"] is None for item in cases),
            } for model in MODELS},
            "summaries": summaries, "cases": cases,
            "strict_0_6b_delivery_conclusion": "NOT_RUN_NO_RELEASE_DECISION",
            "winner": None, "repeated_run_stability": "NOT_RUN"}


def compare_frozen(gold_dir: Path, baseline_dirs: dict[str, Path],
                   profiles: dict[str, dict], tokenizer_dirs: dict[str, Path],
                   review_files: dict[str, Path], comparison_smoke: Path) -> dict:
    """Require source audits and local pinned tokenizers; no model/API calls."""
    if (set(baseline_dirs) != set(MODELS) or set(profiles) != set(MODELS) or
            set(tokenizer_dirs) != set(MODELS) or set(review_files) != set(MODELS)):
        raise ValueError("T23 comparison requires both independently versioned models")
    gold, _, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
    environment = json.loads((Path(__file__).resolve().parents[2] / "environment.json").read_text())
    pinned = {"strict_0_6b": environment["student"]["revision"],
              "comparison_0_8b": environment["comparison_student"]["revision"]}
    for model, repo in MODELS.items():
        profile = profiles[model]
        if (profile.get("profile_version") != "t23-model-1.0" or
                profile.get("repo") != repo or profile.get("revision") != pinned[model] or
                profile.get("license") != "apache-2.0" or
                profile.get("compatibility_status") != "locally_verified" or
                type(profile.get("template_enable_thinking_false")) is not bool or
                type(profile.get("max_prompt_tokens")) is not int or
                profile["max_prompt_tokens"] < 256 or
                not isinstance(profile.get("tokenizer_config_sha256"), str) or
                not isinstance(profile.get("chat_template_sha256"), str)):
            raise ValueError(f"T23 {model} tokenizer/template or text path is unverified")
    smoke = json.loads(comparison_smoke.read_text(encoding="utf-8"))
    comparison_profile = profiles["comparison_0_8b"]
    if (smoke.get("status") != "ENGINEERING_SMOKE_ONLY_NOT_GOLD_QUALITY" or
            smoke.get("model") != MODELS["comparison_0_8b"] or
            smoke.get("revision") != pinned["comparison_0_8b"] or
            smoke.get("text_class") != "Qwen3_5ForCausalLM" or
            smoke.get("vision_component_loaded") is not False or
            smoke.get("missing_weight_keys") != 0 or
            smoke.get("unexpected_weight_keys") != 0 or
            smoke.get("transformers") != "5.3.0" or
            smoke.get("profile_sha256") != comparison_profile.get("profile_file_sha256") or
            any(smoke.get(name) != comparison_profile.get(name) for name in (
                "model_safetensors_sha256", "tokenizer_config_sha256",
                "chat_template_sha256"))):
        raise ValueError("T23 Qwen3.5 text-only compatibility smoke is absent or mismatched")
    from transformers import AutoTokenizer

    runs = {}
    tokenizers = {}
    metadata = {}
    audits = {}
    decoding = None
    for model in MODELS:
        profile = profiles[model]
        directory = tokenizer_dirs[model]
        if _sha((directory / "tokenizer_config.json").read_bytes()) != profile["tokenizer_config_sha256"]:
            raise ValueError("T23 tokenizer configuration hash mismatch")
        tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True,
                                                   trust_remote_code=False)
        if _sha(tokenizer.chat_template.encode()) != profile["chat_template_sha256"]:
            raise ValueError("T23 chat template hash mismatch")
        tokenizers[model] = tokenizer
        manifest, rows, manifest_sha = _snapshot(baseline_dirs[model], gold_sha,
                                                 gold_manifest["version"], MODELS[model],
                                                 profile["revision"])
        _checked_rows(rows, gold)
        _verified_execution(model, profile, manifest, rows, gold, tokenizer)
        settings = {key: manifest["config"][key] for key in ("temperature", "max_tokens", "seed")}
        if decoding is not None and settings != decoding:
            raise ValueError("T23 base runs used different decoding parameters")
        decoding = settings
        audit = audit_source_support({route: rows[route] for route in ROUTES},
                                     read_reviews(review_files[model]),
                                     dataset_version=gold_manifest["version"],
                                     evaluation_manifest_sha256=manifest_sha)
        if not audit["complete"]:
            raise ValueError(f"T23 {model} source-support audit is incomplete")
        runs[model] = rows
        metadata[model] = {"baseline_manifest_sha256": manifest_sha,
                           "execution": manifest["execution"],
                           "tokenizer_config_sha256": profile["tokenizer_config_sha256"],
                           "chat_template_sha256": profile["chat_template_sha256"],
                           "revision": profile["revision"]}
        audits[model] = audit["layers"]
    report = compare_rows(gold, runs, tokenizers, profiles,
                          dataset_version=gold_manifest["version"])
    report.update({"gold_manifest_sha256": gold_sha, "model_versions": metadata,
                   "decoding": decoding, "source_support": audits,
                   "comparison_smoke_sha256": _sha(comparison_smoke.read_bytes()),
                   "comparability_limits": ["tokenizers differ; compare common text coverage",
                        "backends and model architecture may differ; CPU performance not measured",
                        "one baseline run per model does not establish stability"],
                   "strict_0_6b_delivery_conclusion": "PENDING_PREDECLARED_RELEASE_THRESHOLDS"})
    return report
