"""Qwen3.5 text-only export, guarded by real T23/T16 frozen evidence."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from .ablation import GROUPS, assess_final, compare, freeze_validation
from .metrics_provenance import rules_provenance
from .pilot_evidence import verify_real_pilot_artifacts
from .pilot_training import _file_sha
from .split_pack import _gold_snapshot
from .t17_export import QUANT_TYPES, _artifact, _command, _json, _read, _review_time, _revision
from .t23_matrix import compare_four_arm_matrices
from .t23_training import REPO, REVISION, verify_qwen35_text_files

EXPORT_VERSION = "t23-text-export-1"
SELECTED = {"finetuned", "finetuned_rag"}


def _spec(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def preflight(*, model_dir: Path, profile_path: Path, adapter_dir: Path,
              pilot_manifest: Path, gold_dir: Path, strict_spec: Path,
              comparison_spec: Path, matrix_report: Path, index_dir: Path,
              approval_path: Path, pilot_paths: dict[str, dict[str, Path]],
              selection_path: Path, environment: Path, llama_cpp: Path,
              quantizer: Path, validation_spec: Path | None = None,
              validation_report: Path | None = None,
              validation_freeze: Path | None = None,
              final_assessment: Path | None = None) -> dict:
    """Recompute final quality/identity gates before loading weights or adapters."""
    gold, _, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
    if len(gold) < 300:
        raise ValueError("T23 export needs at least 300 frozen Gold cases")
    strict = _spec(strict_spec)
    comparison = _spec(comparison_spec)
    if (strict.get("stage") != "final" or comparison.get("stage") != "final" or
            Path(strict.get("gold_dir", "")).resolve() != gold_dir.resolve() or
            Path(comparison.get("gold_dir", "")).resolve() != gold_dir.resolve()):
        raise ValueError("T23 export needs both final model matrices on this Gold")
    refreshed = compare_four_arm_matrices(strict, comparison, index_dir,
                                          approval_path=approval_path,
                                          pilot_paths=pilot_paths)
    frozen = _read(matrix_report)
    if (refreshed != frozen or refreshed.get("stage") != "final" or
            refreshed.get("dataset_sha256") != gold_sha or
            refreshed.get("status") != "REVIEW_REQUIRED" or refreshed.get("blockers") or
            refreshed.get("case_count") != len(gold) or
            refreshed.get("comparable_arm_rows") != refreshed.get("paired_arm_rows")):
        raise ValueError("T23 full matrix lacks same-Gold comparable accepted evidence")
    if any(value is None or not value.is_file() for value in (
            validation_spec, validation_report, validation_freeze, final_assessment)):
        raise ValueError("T23 validation freeze and final quality assessment are absent")
    validation = compare(_spec(validation_spec))
    saved_validation = _read(validation_report)
    freeze = _read(validation_freeze)
    final_08 = refreshed["model_matrices"]["comparison_0_8b"]
    assessment = assess_final(final_08, freeze)
    saved_assessment = _read(final_assessment)
    if (validation != saved_validation or validation.get("stage") != "validation" or
            validation.get("status") != "REVIEW_REQUIRED" or validation.get("blockers") or
            freeze != freeze_validation(validation, freeze.get("candidate"), freeze.get(
                "reason")) or
            assessment != saved_assessment or assessment.get("status") !=
            "HUMAN_DECISION_REQUIRED" or assessment.get("blockers") or
            assessment.get("final_dataset_sha256") != gold_sha or
            assessment.get("final_report_sha256") != hashlib.sha256(_json(
                final_08)).hexdigest() or
            any(not check.get("passed") for checks in assessment.get(
                "quality_gates", {}).values() for check in checks.values()) or
            not assessment.get("quality_gates")):
        raise ValueError("T23 validation freeze or final quality assessment is unverified")
    selection = _read(selection_path)
    candidate, route = selection.get("candidate"), selection.get("route")
    if (selection.get("selection_version") != "t23-export-selection-1" or
            selection.get("status") != "approved_for_export" or
            selection.get("model") != REPO or candidate not in SELECTED or
            candidate not in GROUPS or route not in {"direct", "layered"} or
            selection.get("final_matrix_sha256") != _file_sha(matrix_report) or
            selection.get("validation_freeze_sha256") != _file_sha(validation_freeze) or
            selection.get("final_assessment_sha256") != _file_sha(final_assessment) or
            freeze.get("candidate") != candidate or
            assessment.get("candidate") != candidate or
            not isinstance(selection.get("reviewer_id"), str) or
            not selection["reviewer_id"].strip() or
            not _review_time(selection.get("approved_at"))):
        raise ValueError("T23 explicit 0.8B export selection is absent or changed")
    selected = refreshed["model_matrices"]["comparison_0_8b"]["runs"][candidate]["binding"]
    route_pilot = pilot_paths["comparison_0_8b"][route]
    pilot_evidence = verify_real_pilot_artifacts(route_pilot, route=route, model=REPO)
    if (Path(pilot_manifest).resolve() != Path(route_pilot).resolve() or
            Path(adapter_dir).resolve() != Path(route_pilot).resolve().parent / "adapter" or
            selected.get("dataset_role") != "final" or
            selected.get("dataset_sha256") != gold_sha or
            selected.get("base_model_revision") != REVISION or
            selected.get("adapter_sha256", {}).get(route) != pilot_evidence[
                "adapter_model_sha256"] or
            selection.get("selected_binding") != selected or
            selection.get("pilot_manifest_sha256") != _file_sha(pilot_manifest)):
        raise ValueError("T23 selected adapter differs from its audited route")
    model = verify_qwen35_text_files(model_dir, profile_path)
    if model["repo"] != REPO or model["revision"] != REVISION:
        raise ValueError("T23 export base model changed")
    pin = _read(environment)
    converter = llama_cpp / "convert_hf_to_gguf.py"
    server = quantizer.parent / "llama-server"
    if (_revision(llama_cpp) != pin["llama_cpp"]["revision"] or
            not converter.is_file() or not quantizer.is_file() or not server.is_file()):
        raise ValueError("T23 export converter or quantizer is not fixed")
    base = {name: _artifact(model_dir / name) for name in (
        "config.json", "tokenizer_config.json", "tokenizer.json",
        "chat_template.jinja", "model.safetensors-00001-of-00001.safetensors",
        "model.safetensors.index.json", "LICENSE")}
    adapter = {name: _artifact(adapter_dir / name) for name in (
        "adapter_model.safetensors", "adapter_config.json")}
    return {"export_version": EXPORT_VERSION, "status": "PREFLIGHT_ONLY_NO_EXPORT",
            "model": {"repo": REPO, "revision": REVISION, "files": base,
                      "profile_sha256": model["profile_sha256"],
                      "text_only": True},
            "route": route, "candidate": candidate, "gold_version": gold_manifest["version"],
            "gold_manifest_sha256": gold_sha,
            "adapter": {"files": adapter, "pilot_manifest_sha256": _file_sha(pilot_manifest),
                        "pilot_evidence": pilot_evidence},
            "matrix": {"report_sha256": _file_sha(matrix_report),
                       "strict_spec_sha256": _file_sha(strict_spec),
                       "comparison_spec_sha256": _file_sha(comparison_spec),
                       "approval_sha256": _file_sha(approval_path),
                       "selection_sha256": _file_sha(selection_path),
                       "validation_spec_sha256": _file_sha(validation_spec),
                       "validation_report_sha256": _file_sha(validation_report),
                       "validation_freeze_sha256": _file_sha(validation_freeze),
                       "final_assessment_sha256": _file_sha(final_assessment)},
            "inference_binding": refreshed["model_matrices"]["comparison_0_8b"]["runs"][
                "finetuned"]["binding"],
            "selected_inference_binding": selected,
            "converter": {"llama_cpp_revision": pin["llama_cpp"]["revision"],
                          "script_sha256": _file_sha(converter),
                          "quantizer_sha256": _file_sha(quantizer),
                          "server_sha256": _file_sha(server)},
            "calibration": None}


def _merge_text_model(model_dir: Path, adapter_dir: Path, merged_dir: Path) -> None:
    """Merge only the native Qwen3.5 causal text class; no visual checkpoint."""
    import torch
    from peft import PeftModel

    from .t23_training import load_qwen35_text_model

    profile_path = Path(__file__).resolve().parents[2] / "configs/t23-qwen3.5-0.8b-profile.json"
    model_info = verify_qwen35_text_files(model_dir, profile_path)
    base = load_qwen35_text_model(model_dir, model_info, torch)
    merged = PeftModel.from_pretrained(base, adapter_dir, is_trainable=False).merge_and_unload(
        safe_merge=True)
    merged.save_pretrained(merged_dir, safe_serialization=True)
    for name in ("tokenizer.json", "tokenizer_config.json", "chat_template.jinja",
                 "vocab.json", "merges.txt", "LICENSE"):
        source = model_dir / name
        if source.is_file():
            shutil.copy2(source, merged_dir / name)


def merge(*, paths: dict, output_root: Path, version: str,
          merger=_merge_text_model) -> dict:
    """Write one immutable text-only merged candidate after full real-data preflight."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid T23 export version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T23 export version already exists")
    evidence = preflight(**paths)
    output_root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".t23-export-" + version + "-", dir=output_root))
    try:
        merged_dir = temporary / "merged_hf"
        merged_dir.mkdir()
        merger(paths["model_dir"], paths["adapter_dir"], merged_dir)
        snapshot = temporary / "adapter_snapshot"
        snapshot.mkdir()
        for name, item in evidence["adapter"]["files"].items():
            source = paths["adapter_dir"] / name
            if _artifact(source)["sha256"] != item["sha256"]:
                raise ValueError("T23 route adapter changed during merge")
            shutil.copy2(source, snapshot / name)
        merged = {name: _artifact(merged_dir / name) for name in (
            "config.json", "model.safetensors", "tokenizer_config.json",
            "tokenizer.json", "chat_template.jinja")}
        if any(merged[name]["sha256"] != evidence["model"]["files"][name]["sha256"]
               for name in ("tokenizer_config.json", "tokenizer.json", "chat_template.jinja")):
            raise ValueError("T23 merged tokenizer or non-thinking template changed")
        result = {**evidence, "status": "MERGED_PENDING_PREPOST_QUALITY",
                  "version": version, "merged_hf": merged,
                  "merged_weight_sha256": merged["model.safetensors"]["sha256"]}
        (temporary / "manifest.json").write_bytes(_json(result) + b"\n")
        temporary.rename(target)
        return result
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def _approval(path: Path, report_path: Path, stage: str, current: dict,
              export_dir: Path) -> dict:
    """Recompute real stage snapshots and require a separate human declaration."""
    if stage not in {"adapter_to_merged", "merged_to_f16"}:
        raise ValueError("T23 unknown conversion approval stage")
    from .t23_regression import REGRESSION_VERSION, compare_stages

    approval, report = _read(path), _read(report_path)
    evidence_paths = report.get("evidence_paths")
    if (not isinstance(evidence_paths, dict) or
            set(evidence_paths) != {"left_dir", "right_dir", "left_reviews",
                                    "right_reviews", "gold_dir", "export_dir"} or
            Path(evidence_paths["export_dir"]).resolve() != export_dir.resolve()):
        raise ValueError("T23 stage approval lacks its original report snapshots")
    refreshed = compare_stages(
        stage_pair=stage,
        left_dir=Path(evidence_paths["left_dir"]),
        right_dir=Path(evidence_paths["right_dir"]),
        left_reviews=Path(evidence_paths["left_reviews"]) if evidence_paths[
            "left_reviews"] else None,
        right_reviews=Path(evidence_paths["right_reviews"]) if evidence_paths[
            "right_reviews"] else None,
        gold_dir=Path(evidence_paths["gold_dir"]), export_dir=export_dir)
    left, right = ("adapter", "merged") if stage == "adapter_to_merged" else ("merged", "f16")
    expected = {"adapter": current["adapter"]["files"]["adapter_model.safetensors"]["sha256"],
                "merged": current["merged_weight_sha256"]}
    if stage == "merged_to_f16":
        expected["f16"] = current["f16"]["sha256"]
    audits = report.get("source_audits") or {}
    route = current["route"]
    if (approval.get("approval_version") != "t23-stage-approval-1" or
            approval.get("stage") != stage or
            approval.get("status") != "approved_after_review" or
            approval.get("report_sha256") != _file_sha(report_path) or
            not isinstance(approval.get("reviewer_id"), str) or
            not approval["reviewer_id"].strip() or
            not _review_time(approval.get("approved_at")) or
            refreshed != report or report.get("status") != "REVIEW_REQUIRED" or
            report.get("regression_version") != REGRESSION_VERSION or
            report.get("stage_pair") != stage or report.get("issues") or
            report.get("route") != route or
            report.get("rules_provenance") != rules_provenance() or
            report.get("gold_manifest_sha256") != current["gold_manifest_sha256"] or
            type(report.get("case_count")) is not int or report["case_count"] < 300 or
            any(report.get("artifacts", {}).get(name) != expected[name]
                for name in (left, right)) or
            any(not audits.get(name, {}).get("complete") for name in (left, right)) or
            any(set(report.get("summaries", {}).get(name, {})) != {route}
                for name in (left, right))):
        raise ValueError("T23 stage quality approval is absent or for another comparison")
    return {"approval_sha256": _file_sha(path), "report_sha256": _file_sha(report_path)}


def _advance(directory: Path, expected_status: str, next_status: str, updates: dict) -> dict:
    manifest_path = directory / "manifest.json"
    current = _read(manifest_path)
    if current.get("export_version") != EXPORT_VERSION or current.get("status") != expected_status:
        raise ValueError("T23 export stage is out of order or already completed")
    result = {**current, **updates, "status": next_status}
    temporary = manifest_path.with_suffix(".json.tmp")
    temporary.write_bytes(_json(result) + b"\n")
    temporary.replace(manifest_path)
    return result


def convert_f16(directory: Path, *, python: Path, llama_cpp: Path,
                quality_report: Path, approval: Path, timeout: int = 3600,
                command=_command) -> dict:
    current = _read(directory / "manifest.json")
    if current.get("export_version") != EXPORT_VERSION or current.get(
            "status") != "MERGED_PENDING_PREPOST_QUALITY":
        raise ValueError("T23 merged text quality gate is not pending")
    proof = _approval(approval, quality_report, "adapter_to_merged", current, directory)
    if (_artifact(directory / "merged_hf/model.safetensors")["sha256"] !=
            current["merged_weight_sha256"] or
            any(_artifact(directory / "merged_hf" / name)["sha256"] != item["sha256"]
                for name, item in current["merged_hf"].items())):
        raise ValueError("T23 approved merged artifact changed before conversion")
    converter = llama_cpp / "convert_hf_to_gguf.py"
    if _file_sha(converter) != current["converter"]["script_sha256"]:
        raise ValueError("T23 pinned converter changed")
    output = directory / "f16.gguf"
    temporary = directory / "f16.tmp.gguf"
    if output.exists() or temporary.exists():
        raise FileExistsError("T23 F16 artifact already exists or needs inspection")
    try:
        command([str(python), str(converter), str(directory / "merged_hf"),
                 "--outfile", str(temporary), "--outtype", "f16"],
                log=directory / "convert-f16.log", timeout=timeout)
        _artifact(temporary)
        temporary.rename(output)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return _advance(directory, "MERGED_PENDING_PREPOST_QUALITY", "F16_PENDING_QUALITY",
                    {"f16": _artifact(output), "adapter_to_merged_approval": proof})


def quantize(directory: Path, *, quantizer: Path, quality_report: Path,
             approval: Path, timeout: int = 3600, command=_command) -> dict:
    current = _read(directory / "manifest.json")
    if current.get("export_version") != EXPORT_VERSION or current.get(
            "status") != "F16_PENDING_QUALITY":
        raise ValueError("T23 F16 quality gate is not pending")
    proof = _approval(approval, quality_report, "merged_to_f16", current, directory)
    if (_file_sha(quantizer) != current["converter"]["quantizer_sha256"] or
            _artifact(directory / "f16.gguf")["sha256"] != current["f16"]["sha256"]):
        raise ValueError("T23 F16 source or pinned quantizer changed")
    if any((directory / f"{name}.gguf").exists() or
           (directory / f"{name}.tmp.gguf").exists() for name in QUANT_TYPES):
        raise FileExistsError("T23 quantized artifact already exists")
    outputs = {}
    temporary = {name: directory / f"{name}.tmp.gguf" for name in QUANT_TYPES}
    try:
        for name, quant_type in QUANT_TYPES.items():
            path = temporary[name]
            command([str(quantizer), str(directory / "f16.gguf"), str(path), quant_type],
                    log=directory / f"quantize-{name}.log", timeout=timeout)
            _artifact(path)
        for name, quant_type in QUANT_TYPES.items():
            path = directory / f"{name}.gguf"
            temporary[name].rename(path)
            outputs[name] = {**_artifact(path), "quant_type": quant_type,
                             "source_f16_sha256": current["f16"]["sha256"],
                             "calibration": None}
    except BaseException:
        for path in temporary.values():
            path.unlink(missing_ok=True)
        raise
    return _advance(directory, "F16_PENDING_QUALITY", "QUANTIZED_PENDING_REGRESSION",
                    {"quantized": outputs, "merged_to_f16_approval": proof})
