"""Fail-closed T17 merge, F16 conversion and quantization orchestration."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from .ablation import GROUPS, assess_final, compare
from .ablation import VERSION as ABLATION_VERSION
from .metrics_provenance import rules_provenance
from .pilot_runner import _sha_report
from .pilot_training import _file_sha
from .split_pack import _gold_snapshot

EXPORT_VERSION = "t17-export-1.0"
QUANT_TYPES = {"q8_0": "Q8_0", "q5_k_m": "Q5_K_M", "q4_k_m": "Q4_K_M"}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode()


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _artifact(path: Path) -> dict:
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError("T17 artifact is missing or empty: " + str(path))
    return {"sha256": _file_sha(path), "bytes": path.stat().st_size,
            "file": path.name}


def _revision(repository: Path) -> str:
    result = subprocess.run(["git", "-C", str(repository), "rev-parse", "HEAD"],
                            check=True, capture_output=True, text=True, timeout=15)
    return result.stdout.strip()


def _review_time(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def preflight(*, environment: Path, model_dir: Path, adapter_dir: Path,
              pilot_manifest: Path, final_matrix: Path, final_assessment: Path,
              validation_freeze: Path, selection: Path, gold_dir: Path, final_spec: Path,
              llama_cpp: Path, quantizer: Path, license_file: Path) -> dict:
    """Check all real-data gates and pinned source files before model loading."""
    pin = _read(environment)
    student = pin["student"]
    if (student.get("repo") != "Qwen/Qwen3-0.6B" or
            student.get("mode") != "text-only, non-thinking"):
        raise ValueError("T17 requires the T02 strict non-thinking 0.6B pin")
    base = {name: _artifact(model_dir / name) for name in (
        "config.json", "model.safetensors", "tokenizer_config.json", "tokenizer.json")}
    for name, field in (("config.json", "config_sha256"),
                        ("model.safetensors", "model_safetensors_sha256"),
                        ("tokenizer_config.json", "tokenizer_config_sha256")):
        if base[name]["sha256"] != student[field]:
            raise ValueError("T17 base model differs from T02 pinned " + name)
    tokenizer_config = _read(model_dir / "tokenizer_config.json")
    template = tokenizer_config.get("chat_template")
    if not isinstance(template, str) or _sha(template.encode()) != student[
            "chat_template_sha256"]:
        raise ValueError("T17 chat template differs from T02 pin")
    model_config = _read(model_dir / "config.json")
    special = {"bos_token_id": model_config.get("bos_token_id"),
               "eos_token_id": model_config.get("eos_token_id"),
               "pad_token_id": model_config.get("pad_token_id"),
               "eos_token": tokenizer_config.get("eos_token"),
               "bos_token": tokenizer_config.get("bos_token"),
               "pad_token": tokenizer_config.get("pad_token")}
    if not isinstance(special["eos_token_id"], int) or isinstance(
            special["eos_token_id"], bool):
        raise ValueError("T17 pinned EOS token ID is absent")
    optional_tokens = model_dir / "special_tokens_map.json"
    if optional_tokens.is_file():
        base[optional_tokens.name] = _artifact(optional_tokens)
    pilot = _read(pilot_manifest)
    trainer = pilot.get("trainer") or {}
    adapter = {name: _artifact(adapter_dir / name) for name in (
        "adapter_model.safetensors", "adapter_config.json")}
    route = pilot.get("route")
    if (pilot.get("real_model_training") is not True or
            pilot.get("execution_scope") != "FULL_PILOT" or
            pilot.get("preflight_sha256") != _sha_report(pilot.get("preflight")) or
            pilot.get("test_or_gold_used_for_tuning") is not False or
            type(pilot.get("train_rows")) is not int or pilot["train_rows"] < 2000 or
            type(pilot.get("validation_rows")) is not int or pilot["validation_rows"] < 1 or
            route not in {"direct", "layered"} or
            pilot.get("preflight", {}).get("model", {}).get("revision") != student[
                "revision"] or
            trainer.get("adapter_model_sha256") != adapter["adapter_model.safetensors"]["sha256"] or
            trainer.get("adapter_config_sha256") != adapter["adapter_config.json"]["sha256"]):
        raise ValueError("T17 requires a complete, real T15 pilot adapter")
    adapter_config = _read(adapter_dir / "adapter_config.json")
    if (adapter_config.get("peft_type") != "LORA" or
            adapter_config.get("task_type") != "CAUSAL_LM" or
            adapter_config.get("r") != pilot["preflight"].get("config", {}).get("rank") or
            not isinstance(adapter_config.get("base_model_name_or_path"), str) or
            not adapter_config["base_model_name_or_path"]):
        raise ValueError("T17 LoRA adapter configuration is invalid")
    try:
        from safetensors import safe_open

        with safe_open(adapter_dir / "adapter_model.safetensors", framework="np") as tensors:
            names = list(tensors.keys())
            if (not any("lora_A" in name for name in names) or
                    not any("lora_B" in name for name in names) or
                    any(not all(size > 0 for size in tensors.get_slice(name).get_shape())
                        for name in names)):
                raise ValueError("T17 LoRA tensors are incomplete")
    except (OSError, ValueError, ImportError) as error:
        raise ValueError("T17 adapter is not complete safetensors") from error
    curve_path = pilot_manifest.parent / "training-curve.json"
    curve = _read(curve_path)
    history = curve.get("history")
    if (trainer.get("training_curve_sha256") != _file_sha(curve_path) or
            curve.get("format") != "t15-training-curve-1" or
            not isinstance(history, list) or not history or
            not any(isinstance(item, dict) and "loss" in item for item in history) or
            not any(isinstance(item, dict) and "eval_loss" in item for item in history) or
            any(not isinstance(item, dict) or any(type(value) is float and not math.isfinite(value)
                                                  for value in item.values()) for item in history) or
            any(not any(type(item.get(name)) in (int, float) and
                            math.isfinite(item[name]) and item[name] >= 0
                        for item in history) for name in ("loss", "eval_loss"))):
        raise ValueError("T17 T15 training/validation curve is absent or invalid")
    reload = trainer.get("reload_binding")
    if (not isinstance(reload, dict) or
            reload.get("adapter_model_sha256") != adapter["adapter_model.safetensors"]["sha256"] or
            reload.get("model_revision") != student["revision"] or
            reload.get("tokenizer_sha256") != _sha_report(pilot["preflight"]["tokenizer"]) or
            not isinstance(reload.get("prompt_token_ids_sha256"), str) or
            len(reload["prompt_token_ids_sha256"]) != 64 or
            not isinstance(trainer.get("reload_generated_tokens"), list) or
            not trainer["reload_generated_tokens"] or
            any(type(token) is not int or token < 0 for token in trainer[
                "reload_generated_tokens"])):
        raise ValueError("T17 T15 adapter reload evidence is incomplete")
    # The saved PEFT path may move. The pinned base bytes and revision above,
    # plus adapter bytes below, are the authority; a pathname is not.
    gold, _, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
    matrix, assessment, freeze, decision = (_read(path) for path in (
        final_matrix, final_assessment, validation_freeze, selection))
    spec = _read(final_spec)
    if (spec.get("stage") != "final" or
            Path(spec.get("gold_dir", "")).resolve() != gold_dir.resolve() or
            set(matrix.get("runs", {})) != set(GROUPS) or
            compare(spec) != matrix or assess_final(matrix, freeze) != assessment):
        raise ValueError("T17 final matrix differs from verified T16 four-arm Gold snapshots")
    freeze_payload = {key: value for key, value in freeze.items() if key != "freeze_sha256"}
    if (matrix.get("version") != ABLATION_VERSION or matrix.get("stage") != "final" or
            matrix.get("status") != "REVIEW_REQUIRED" or matrix.get("blockers") != [] or
            matrix.get("dataset_sha256") != gold_sha or
            matrix.get("case_count") != len(gold) or
            assessment.get("version") != ABLATION_VERSION or
            assessment.get("status") != "HUMAN_DECISION_REQUIRED" or
            assessment.get("blockers") != [] or
            assessment.get("final_dataset_sha256") != gold_sha or
            assessment.get("final_report_sha256") != _sha(_json(matrix)) or
            freeze.get("version") != ABLATION_VERSION or
            freeze.get("freeze_sha256") != _sha(_json(freeze_payload)) or
            assessment.get("validation_report_sha256") != freeze.get(
                "validation_report_sha256") or
            decision.get("selection_version") != "t17-selection-1" or
            decision.get("status") != "approved_for_export" or
            decision.get("candidate") != assessment.get("candidate") or
            decision.get("route") != route or
            decision.get("final_matrix_sha256") != _file_sha(final_matrix) or
            decision.get("final_assessment_sha256") != _file_sha(final_assessment) or
            decision.get("validation_freeze_sha256") != _file_sha(validation_freeze) or
            decision.get("gold_manifest_sha256") != gold_sha or
            not isinstance(decision.get("reviewer_id"), str) or
            not decision["reviewer_id"].strip() or
            not _review_time(decision.get("approved_at"))):
        raise ValueError("T17 has no complete frozen T16 export selection")
    candidate = decision["candidate"]
    if (candidate not in {"finetuned", "finetuned_rag"} or
            candidate not in GROUPS or freeze.get("candidate") != candidate or
            matrix["runs"][candidate]["binding"]["adapter_sha256"][route] !=
            adapter["adapter_model.safetensors"]["sha256"] or
            matrix["runs"][candidate]["binding"]["base_model_revision"] != student[
                "revision"] or
            matrix["runs"][candidate]["binding"]["dataset_sha256"] != gold_sha or
            matrix["runs"][candidate]["binding"]["dataset_role"] != "final" or
            any(not check.get("passed") for checks in assessment.get("quality_gates", {}).values()
                for check in checks.values()) or not assessment.get("quality_gates")):
        raise ValueError("T17 selected adapter or quality gates differ from frozen T16")
    converter = llama_cpp / "convert_hf_to_gguf.py"
    if (_revision(llama_cpp) != pin["llama_cpp"]["revision"] or
            not converter.is_file() or not quantizer.is_file() or
            not os.access(quantizer, os.X_OK)):
        raise ValueError("T17 converter/quantizer differs from pinned llama.cpp source")
    license_info = _artifact(license_file)
    if (decision.get("license_id") != "Apache-2.0" or
            decision.get("license_sha256") != license_info["sha256"]):
        raise ValueError("T17 model license declaration is absent or changed")
    return {"export_version": EXPORT_VERSION, "status": "PREFLIGHT_ONLY_NO_EXPORT",
            "route": route, "candidate": candidate, "gold_version": gold_manifest["version"],
            "gold_manifest_sha256": gold_sha,
            "model": {"repo": student["repo"], "revision": student["revision"],
                      "files": base, "special_tokens": special,
                      "chat_template_sha256": student["chat_template_sha256"],
                      "non_thinking_kwargs": student["chat_template_kwargs"]},
            "adapter": {"files": adapter, "pilot_manifest_sha256": _file_sha(pilot_manifest),
                        "saved_base_path": adapter_config["base_model_name_or_path"]},
            "selection": {"decision_sha256": _file_sha(selection),
                          "final_spec_sha256": _file_sha(final_spec),
                          "matrix_sha256": _file_sha(final_matrix),
                          "assessment_sha256": _file_sha(final_assessment),
                          "freeze_sha256": _file_sha(validation_freeze)},
            "inference_binding": matrix["runs"]["finetuned"]["binding"],
            "selected_inference_binding": matrix["runs"][candidate]["binding"],
            "converter": {"llama_cpp_revision": pin["llama_cpp"]["revision"],
                          "script_sha256": _file_sha(converter),
                          "quantizer_sha256": _file_sha(quantizer),
                          "server_sha256": _file_sha(quantizer.parent / "llama-server")},
            "license": {"id": decision["license_id"], **license_info},
            "calibration": None}


def _merge_lora(model_dir: Path, adapter_dir: Path, merged_dir: Path) -> None:
    """Local CPU merge; called only after preflight, never downloads weights."""
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM

    base = AutoModelForCausalLM.from_pretrained(model_dir, local_files_only=True,
                                                trust_remote_code=False,
                                                torch_dtype=torch.float32)
    merged = PeftModel.from_pretrained(base, adapter_dir, is_trainable=False).merge_and_unload(
        safe_merge=True)
    merged.save_pretrained(merged_dir, safe_serialization=True)
    for name in ("tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
                 "vocab.json", "merges.txt"):
        source = model_dir / name
        if source.is_file():
            shutil.copy2(source, merged_dir / name)


def merge(*, paths: dict[str, Path], output_root: Path, version: str,
          merger=_merge_lora) -> dict:
    """Create a new immutable merged candidate; never run on missing gates."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid T17 version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T17 version already exists")
    evidence = preflight(**paths)
    output_root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".t17-" + version + "-", dir=output_root))
    try:
        merged_dir = temporary / "merged_hf"
        merged_dir.mkdir()
        merger(paths["model_dir"], paths["adapter_dir"], merged_dir)
        adapter_snapshot = temporary / "adapter_snapshot"
        adapter_snapshot.mkdir()
        for name in evidence["adapter"]["files"]:
            source = paths["adapter_dir"] / name
            if _artifact(source)["sha256"] != evidence["adapter"]["files"][name]["sha256"]:
                raise ValueError("T17 adapter changed during merge")
            shutil.copy2(source, adapter_snapshot / name)
        merged = {name: _artifact(merged_dir / name) for name in (
            "config.json", "model.safetensors", "tokenizer_config.json", "tokenizer.json")}
        if (merged["tokenizer_config.json"]["sha256"] != evidence["model"]["files"][
                "tokenizer_config.json"]["sha256"] or
                merged["tokenizer.json"]["sha256"] != evidence["model"]["files"][
                    "tokenizer.json"]["sha256"]):
            raise ValueError("T17 merged tokenizer changed from pinned base")
        result = {**evidence, "status": "MERGED_PENDING_PREPOST_QUALITY",
                  "version": version, "merged_hf": merged,
                  "merged_weight_sha256": merged["model.safetensors"]["sha256"]}
        (temporary / "manifest.json").write_bytes(_json(result) + b"\n")
        temporary.rename(target)
        return result
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def _command(argv: list[str], *, log: Path, timeout: int) -> None:
    with log.open("wb") as output:
        subprocess.run(argv, stdout=output, stderr=subprocess.STDOUT, check=True,
                       timeout=timeout, env={**os.environ, "HF_HUB_OFFLINE": "1",
                                             "TRANSFORMERS_OFFLINE": "1"})


def _approval(path: Path, report_path: Path, stage: str, current: dict) -> dict:
    approval = _read(path)
    report = _read(report_path)
    left, right = ("adapter", "merged") if stage == "adapter_to_merged" else (
        "merged", "f16")
    expected = {"adapter": current["adapter"]["files"]["adapter_model.safetensors"]["sha256"],
                "merged": current["merged_weight_sha256"]}
    if stage == "merged_to_f16":
        expected["f16"] = current["f16"]["sha256"]
    audits = report.get("source_audits") or {}
    route = current.get("route")
    paths = report.get("evidence_paths")
    if not isinstance(paths, dict) or set(paths) != {"left_dir", "right_dir", "left_reviews",
                                          "right_reviews", "gold_dir", "export_dir"}:
        raise ValueError("T17 stage quality approval lacks reviewable stage snapshots")
    from .t17_regression import compare_stages

    refreshed = compare_stages(stage_pair=stage,
        left_dir=Path(paths["left_dir"]), right_dir=Path(paths["right_dir"]),
        left_reviews=Path(paths["left_reviews"]) if paths["left_reviews"] else None,
        right_reviews=Path(paths["right_reviews"]) if paths["right_reviews"] else None,
        gold_dir=Path(paths["gold_dir"]), export_dir=Path(paths["export_dir"]))
    if (approval.get("approval_version") != "t17-stage-approval-1" or
            approval.get("stage") != stage or
            approval.get("status") != "approved_after_review" or
            approval.get("report_sha256") != _file_sha(report_path) or
            not isinstance(approval.get("reviewer_id"), str) or
            not approval["reviewer_id"].strip() or
            not _review_time(approval.get("approved_at")) or
            report.get("status") != "REVIEW_REQUIRED" or
            report.get("regression_version") != "t17-regression-1.0" or
            report.get("stage_pair") != stage or report.get("issues") or
            refreshed != report or report.get("route") != route or
            report.get("rules_provenance") != rules_provenance() or
            report.get("gold_manifest_sha256") != current["gold_manifest_sha256"] or
            type(report.get("case_count")) is not int or report["case_count"] < 300 or
            any(report.get("artifacts", {}).get(name) != expected[name]
                for name in (left, right)) or
            any(not audits.get(name, {}).get("complete") for name in (left, right)) or
            any(set(report.get("summaries", {}).get(name, {})) != {route}
                for name in (left, right))):
        raise ValueError("T17 stage quality approval is absent or for another comparison")
    return {"approval_sha256": _file_sha(path), "report_sha256": _file_sha(report_path)}


def _advance(directory: Path, expected_status: str, next_status: str,
             updates: dict) -> dict:
    manifest_path = directory / "manifest.json"
    current = _read(manifest_path)
    if current.get("export_version") != EXPORT_VERSION or current.get("status") != expected_status:
        raise ValueError("T17 export stage is out of order or already completed")
    result = {**current, **updates, "status": next_status}
    temporary = manifest_path.with_suffix(".json.tmp")
    temporary.write_bytes(_json(result) + b"\n")
    temporary.replace(manifest_path)
    return result


def convert_f16(directory: Path, *, python: Path, llama_cpp: Path,
                quality_report: Path, approval: Path, timeout: int = 3600,
                command=_command) -> dict:
    current = _read(directory / "manifest.json")
    if current.get("status") != "MERGED_PENDING_PREPOST_QUALITY":
        raise ValueError("T17 merge quality gate is not pending")
    proof = _approval(approval, quality_report, "adapter_to_merged", current)
    if (_artifact(directory / "merged_hf/model.safetensors")["sha256"] !=
            current["merged_weight_sha256"] or
            any(_artifact(directory / "merged_hf" / name)["sha256"] != item["sha256"]
                for name, item in current["merged_hf"].items())):
        raise ValueError("T17 approved merged artifact changed before conversion")
    converter = llama_cpp / "convert_hf_to_gguf.py"
    if _file_sha(converter) != current["converter"]["script_sha256"]:
        raise ValueError("T17 pinned converter changed")
    output = directory / "f16.gguf"
    if output.exists():
        raise FileExistsError("T17 F16 artifact already exists")
    temporary = directory / "f16.tmp.gguf"
    if temporary.exists():
        raise FileExistsError("T17 unfinished F16 artifact needs inspection")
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
    if current.get("status") != "F16_PENDING_QUALITY":
        raise ValueError("T17 F16 quality gate is not pending")
    proof = _approval(approval, quality_report, "merged_to_f16", current)
    if (_file_sha(quantizer) != current["converter"]["quantizer_sha256"] or
            _artifact(directory / "f16.gguf")["sha256"] != current["f16"]["sha256"]):
        raise ValueError("T17 F16 input or pinned quantizer changed")
    if any((directory / f"{name}.gguf").exists() or
           (directory / f"{name}.tmp.gguf").exists() for name in QUANT_TYPES):
        raise FileExistsError("T17 quantized artifact already exists")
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
