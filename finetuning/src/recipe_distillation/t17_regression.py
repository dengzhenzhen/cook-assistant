"""Compare each T17 model stage on the same frozen T10 cases and T12 rules."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .evaluation import summarize
from .metrics_provenance import rules_provenance
from .model_comparison import _case_ids
from .source_support import audit_source_support, load_evaluation, read_reviews
from .split_pack import _gold_snapshot
from .t17_export import EXPORT_VERSION, _artifact, _read
from .training_protocol import messages

REGRESSION_VERSION = "t17-regression-1.0"
PAIRS = {"adapter_to_merged": ("adapter", "merged"),
         "merged_to_f16": ("merged", "f16"),
         "f16_to_q8_0": ("f16", "q8_0"),
         "q8_0_to_q5_k_m": ("q8_0", "q5_k_m"),
         "q5_k_m_to_q4_k_m": ("q5_k_m", "q4_k_m")}


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _expected_artifact(export_dir: Path, export_manifest: dict, stage: str) -> str:
    if stage == "adapter":
        return export_manifest["adapter"]["files"]["adapter_model.safetensors"]["sha256"]
    if stage == "merged":
        path, expected = (export_dir / "merged_hf/model.safetensors",
                          export_manifest["merged_weight_sha256"])
    elif stage == "f16":
        path, expected = export_dir / "f16.gguf", export_manifest["f16"]["sha256"]
    else:
        path, expected = export_dir / f"{stage}.gguf", export_manifest["quantized"][stage][
            "sha256"]
    if _artifact(path)["sha256"] != expected:
        raise ValueError("T17 export artifact changed after stage manifest")
    return expected


def _snapshot(directory: Path, expected_stage: str, artifact_sha: str,
              gold: list[dict], gold_version: str, gold_sha: str,
              binding: dict, route: str, model_files: dict, *,
              execution_key: str = "t17_execution",
              runner_sha256: str | None = None) -> tuple[dict, dict, str]:
    manifest_bytes = (directory / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    execution = manifest.get(execution_key)
    expected_runner_sha = runner_sha256 or _artifact(Path(__file__).with_name(
        "t17_stage_run.py"))["sha256"]
    if (manifest.get("rules_provenance") != rules_provenance() or
            manifest.get("gold_manifest_sha256") != gold_sha or
            manifest.get("gold_version") != gold_version or
            manifest.get("case_count") != len(gold) or
            not isinstance(execution, dict) or
            execution.get("stage") != expected_stage or
            execution.get("route") != route or
            execution.get("evidence_scope") != "REAL_LOCAL_EXECUTION" or
            execution.get("artifact_sha256") != artifact_sha or
            execution.get("model_revision") != binding.get("base_model_revision") or
            execution.get("non_thinking") is not True or
            execution.get("backend") not in {"transformers_native_text", "llama_server_local"} or
            execution.get("runner_sha256") != expected_runner_sha or
            execution.get("decoding_sha256") != binding.get("decoding_sha256") or
            execution.get("prompt_sha256") != binding.get("prompt_sha256") or
            execution.get("tokenizer_sha256") != binding.get("tokenizer_sha256")):
        raise ValueError("T17 stage evaluation lacks pinned runtime/Gold evidence")
    rows = load_evaluation(directory)
    if set(rows) != {route}:
        raise ValueError("T17 requires the selected adapter route per stage")
    ids = _case_ids(gold)
    current = rows[route]
    if ([row["request_id"] for row in current] != ids or
            any(row.get("route") != route or row.get("gold") != reference["final"] or
                row.get("mode") != reference["request"]["mode"] or
                row.get("input_policy") != binding.get("model_input_policy") or
                row.get("source_text") != (reference["request"]["text"] if
                    reference["request"]["mode"] == "extract_text" else None) or
                row.get("request") != reference["request"]
                for row, reference in zip(current, gold, strict=True))):
        raise ValueError("T17 stage rows do not match frozen Gold identities and labels")
    gguf_tokenizer = None
    if execution["backend"] == "llama_server_local":
        from transformers import AutoTokenizer

        if not model_files:
            raise ValueError("T17 GGUF audit lacks pinned tokenizer files")
        model_dir = Path(execution["model_dir"])
        if any(_artifact(model_dir / name)["sha256"] != item["sha256"]
               for name, item in model_files.items()):
            raise ValueError("T17 GGUF audit tokenizer differs from frozen base")
        gguf_tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True,
                                                       trust_remote_code=False)
    for row in current:
        if row.get("runner_error") is not None:
            continue
        details = row.get("execution")
        chat = messages(row["request"], row["source_text"], route)
        if (not isinstance(details, dict) or
                details.get("model_messages_sha256") != _sha(json.dumps(chat,
                    ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()) or
                (execution["backend"] == "transformers_native_text" and
                 (not isinstance(details.get("prompt_token_ids_sha256"), str) or
                  type(details.get("prompt_token_count")) is not int)) or
                (execution["backend"] == "llama_server_local" and
                 (not isinstance(details.get("prompt_sha256"), str) or
                  not isinstance(details.get("server_prompt_sha256"), str)))):
            raise ValueError("T17 successful row lacks actual local prompt execution evidence")
        if gguf_tokenizer is not None:
            from .t17_stage_run import _render_gguf_prompt

            rendered, ids = _render_gguf_prompt(gguf_tokenizer, chat,
                                                model=execution.get("model", "Qwen/Qwen3-0.6B"))
            prompt_sha = _sha(rendered.encode())
            if (details["prompt_sha256"] != prompt_sha or
                    details["server_prompt_sha256"] != prompt_sha or
                    details.get("prompt_token_count_local") != len(ids)):
                raise ValueError("T17 persisted GGUF prompt differs from actual request")
    return manifest, rows, _sha(manifest_bytes)


def _rate(report: dict, *path: str) -> float | None:
    item = report["overall"]
    for key in path:
        item = item[key]
    return item.get("value")


def compare_stages(*, stage_pair: str, left_dir: Path, right_dir: Path,
                   left_reviews: Path | None, right_reviews: Path | None,
                   gold_dir: Path, export_dir: Path,
                   export_version: str = EXPORT_VERSION,
                   execution_key: str = "t17_execution",
                   runner_sha256: str | None = None,
                   regression_version: str = REGRESSION_VERSION) -> dict:
    """Report deltas; never declare an automatic quantization winner."""
    if stage_pair not in PAIRS:
        raise ValueError("unknown T17 stage transition")
    export_manifest = _read(export_dir / "manifest.json")
    if export_manifest.get("export_version") != export_version:
        raise ValueError("T17 export manifest is absent or stale")
    gold, _, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
    if export_manifest.get("gold_manifest_sha256") != gold_sha:
        raise ValueError("T17 export and evaluation Gold versions differ")
    binding = export_manifest.get("inference_binding")
    route = export_manifest.get("route")
    if route not in {"direct", "layered"}:
        raise ValueError("T17 export lacks route-specific adapter binding")
    if not isinstance(binding, dict) or binding.get("dataset_sha256") != gold_sha:
        raise ValueError("T17 export lacks frozen T16 inference binding")
    stages = PAIRS[stage_pair]
    if execution_key != "t17_execution" and not runner_sha256:
        raise ValueError("T23 stage regression needs its actual runner SHA")
    artifacts = [_expected_artifact(export_dir, export_manifest, stage) for stage in stages]
    snapshots = [_snapshot(directory, stage, artifact_sha, gold, gold_manifest["version"],
                           gold_sha, binding, route,
                           export_manifest.get("model", {}).get("files", {}),
                           execution_key=execution_key, runner_sha256=runner_sha256)
                 for directory, stage, artifact_sha in zip(
                               (left_dir, right_dir), stages, artifacts, strict=True)]
    execution = [snapshot[0][execution_key] for snapshot in snapshots]
    for key in ("model_revision", "decoding_sha256", "prompt_sha256", "tokenizer_sha256"):
        if execution[0][key] != execution[1][key]:
            raise ValueError("T17 stage inference settings differ: " + key)
    for route_name in (route,):
        for before, after in zip(snapshots[0][1][route_name], snapshots[1][1][route_name], strict=True):
            if (before.get("input_policy") != after.get("input_policy") or
                    before.get("source_text") != after.get("source_text") or
                    before.get("strata") != after.get("strata") or
                    before.get("challenge_tags") != after.get("challenge_tags")):
                raise ValueError("T17 stage inputs differ beyond model artifact")
    reports = {stage: {route: summarize(rows[route], dataset_version=gold_manifest["version"],
                                      config=manifest[execution_key])}
               for stage, (manifest, rows, _) in zip(stages, snapshots, strict=True)}
    audits = {}
    issues = []
    for stage, (_, rows, manifest_sha), review_path in zip(
            stages, snapshots, (left_reviews, right_reviews), strict=True):
        if review_path is None:
            audits[stage] = None
            issues.append("source_audit_missing:" + stage)
            continue
        audits[stage] = audit_source_support(rows, read_reviews(review_path),
            dataset_version=gold_manifest["version"], evaluation_manifest_sha256=manifest_sha)
        if not audits[stage]["complete"]:
            issues.append("source_audit_incomplete:" + stage)
    deltas = {}
    for route in (route,):
        left = reports[stages[0]][route]
        right = reports[stages[1]][route]
        paths = {"raw_json": ("raw", "json_parseability"),
                 "recipe_schema": ("final", "recipe_valid_per_attempted"),
                 "ingredient_f1": ("final", "ingredient_entities", "f1"),
                 "numeric_combined": ("final", "explicit_numeric", "combined"),
                 "critical_missed": ("final", "critical_missed_edges"),
                 "automatic_pass": ("automatic_pass_per_N",),
                 "fallback": ("fallback_per_N",)}
        deltas[route] = {}
        for name, path in paths.items():
            before, after = _rate(left, *path), _rate(right, *path)
            deltas[route][name] = {"before": before, "after": after,
                                   "delta": after - before if before is not None and
                                   after is not None else None}
        if all(audits.get(stage) and audits[stage]["complete"] for stage in stages):
            before = audits[stages[0]]["slices"]["route"][route]["final"][
                "unsupported_rate"]["value"]
            after = audits[stages[1]]["slices"]["route"][route]["final"][
                "unsupported_rate"]["value"]
            deltas[route]["unsupported_source_audited"] = {"before": before,
                "after": after, "delta": after - before if before is not None and
                after is not None else None}
    return {"regression_version": regression_version, "status": "BLOCKED" if issues else
            "REVIEW_REQUIRED", "issues": issues, "stage_pair": stage_pair,
            "evidence_paths": {"left_dir": str(left_dir.resolve()),
                               "right_dir": str(right_dir.resolve()),
                               "left_reviews": str(left_reviews.resolve()) if left_reviews else None,
                               "right_reviews": str(right_reviews.resolve()) if right_reviews else None,
                               "gold_dir": str(gold_dir.resolve()),
                               "export_dir": str(export_dir.resolve())},
            "gold_manifest_sha256": gold_sha, "case_count": len(gold), "route": route,
            "rules_provenance": rules_provenance(),
            "stage_manifests": {stage: sha for stage, (_, _, sha) in zip(stages, snapshots,
                                                                          strict=True)},
            "artifacts": dict(zip(stages, artifacts, strict=True)),
            "summaries": reports, "source_audits": audits, "deltas": deltas,
            "winner": None, "manual_decision_required": True}
