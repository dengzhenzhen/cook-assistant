"""Guarded T15 TRL/PEFT pilot execution and resumable checkpoint accounting."""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Callable, ContextManager, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .pilot_training import (
    PilotConfig,
    _file_sha,
    _snapshot,
    mask_assistant_answer,
    pad_masked_batch,
    preflight,
    trainer_configuration,
    validate_resume,
)
from .split_pack import load_pinned_tokenizer

CHECKPOINT_FILES = ("adapter_model.safetensors", "optimizer.pt", "scheduler.pt",
                    "trainer_state.json", "rng_state.pth")


class TinySmokeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    smoke_version: Literal["t15-tiny-smoke-1.0"]
    train_samples: int = Field(strict=True, ge=1, le=16)
    validation_samples: int = Field(strict=True, ge=1, le=8)
    max_steps: int = Field(strict=True, ge=1, le=2)


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _effective_batch(report: dict) -> int:
    config = report["config"]
    count = config["train_microbatch_size"] * config["gradient_accumulation_steps"]
    if (type(count) is not int or count < 1 or
            report.get("effective_train_batch_per_device", count) != count):
        raise ValueError("T15 effective batch differs from frozen training configuration")
    return count


def _atomic_json(path: Path, value: dict) -> None:
    if path.exists():
        raise FileExistsError("T15 versioned manifest already exists")
    temporary = path.with_name(path.name + ".tmp-" + uuid4().hex)
    try:
        with temporary.open("xb") as stream:
            stream.write(_canonical(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
        directory_fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def _budget_state(path: Path, report: dict, elapsed: float, spent: float,
                  peak_gpu_bytes: int) -> None:
    value = {"format": "t15-budget-state-1", "preflight_sha256": _sha_report(report),
             "elapsed_seconds": elapsed, "spent_usd": spent,
             "peak_gpu_memory_bytes": peak_gpu_bytes}
    temporary = path.with_name(path.name + ".tmp-" + uuid4().hex)
    try:
        with temporary.open("xb") as stream:
            stream.write(_canonical(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class BudgetMonitor:
    def __init__(self, report: dict, *, elapsed_seconds: float = 0,
                 spent_usd: float = 0, clock: Callable[[], float] = time.monotonic,
                 sink: Callable[[float, float, int], None] | None = None,
                 peak_gpu_bytes: int = 0):
        self.report = report
        self.clock = clock
        self.started = clock()
        self.previous_elapsed = elapsed_seconds
        self.previous_spent = spent_usd
        self.exhausted = False
        if type(peak_gpu_bytes) is not int or peak_gpu_bytes < 0:
            raise ValueError("T15 peak GPU memory must be a nonnegative integer")
        if peak_gpu_bytes > report["config"]["max_gpu_memory_bytes"]:
            raise ValueError("T15 restored peak GPU memory exceeded ceiling")
        self.peak_gpu_bytes = peak_gpu_bytes
        self.sink = sink
        self._valid(elapsed_seconds, "elapsed_seconds")
        self._valid(spent_usd, "spent_usd")
        self._valid(report["hourly_rate_usd"], "hourly_rate_usd")
        if report["hourly_rate_usd"] <= 0:
            raise ValueError("T15 hourly rate must be positive")

    @staticmethod
    def _valid(value: object, name: str) -> None:
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"T15 {name} must be finite and nonnegative")

    def totals(self) -> tuple[float, float]:
        elapsed = self.previous_elapsed + self.clock() - self.started
        spent = self.previous_spent + ((elapsed - self.previous_elapsed) / 3600) * self.report[
            "hourly_rate_usd"]
        return elapsed, spent

    def check(self, *, loss: float | None = None, gpu_bytes: int | None = None) -> bool:
        elapsed, spent = self.totals()
        self._valid(elapsed, "elapsed_seconds")
        self._valid(spent, "spent_usd")
        if gpu_bytes is not None:
            if type(gpu_bytes) is not int or gpu_bytes < 0:
                raise ValueError("T15 GPU usage is invalid")
            self.peak_gpu_bytes = max(self.peak_gpu_bytes, gpu_bytes)
        if self.sink is not None:
            self.sink(elapsed, spent, self.peak_gpu_bytes)
        if loss is not None and (type(loss) not in (int, float) or not math.isfinite(loss)):
            raise ValueError("T15 nonfinite training or validation loss")
        if gpu_bytes is not None and gpu_bytes > self.report["config"]["max_gpu_memory_bytes"]:
            raise ValueError("T15 GPU memory ceiling exceeded")
        self.exhausted = (elapsed >= self.report["config"]["max_runtime_seconds"] or
                          spent >= self.report["config"]["max_spend_usd"])
        return not self.exhausted


def write_checkpoint_manifest(directory: Path, report: dict, monitor: BudgetMonitor,
                              step: int) -> Path:
    """Write binding only after a complete Trainer checkpoint has been saved."""
    if type(step) is not int or step < 0 or not directory.is_dir():
        raise ValueError("T15 checkpoint directory or step is invalid")
    missing = [name for name in CHECKPOINT_FILES if not (directory / name).is_file()]
    if missing:
        raise ValueError("T15 checkpoint lacks full Trainer/adapter state: " + ", ".join(missing))
    elapsed, spent = monitor.totals()
    monitor._valid(elapsed, "elapsed_seconds")
    monitor._valid(spent, "spent_usd")
    files = {str(path.relative_to(directory)): _file_sha(path)
             for path in directory.rglob("*") if path.is_file() and
             path.name != "pilot-checkpoint-manifest.json"}
    value = {"format": "t15-checkpoint-1", "global_step": step,
             "preflight_sha256": _sha_report(report), "elapsed_seconds": elapsed,
             "spent_usd": spent, "peak_gpu_memory_bytes": monitor.peak_gpu_bytes,
             "effective_train_batch_per_device": _effective_batch(report),
             "files": files}
    target = directory / "pilot-checkpoint-manifest.json"
    _atomic_json(target, value)
    return target


def _sha_report(report: dict) -> str:
    # Retain the earlier validate_resume binding serialization for compatibility.
    return hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()


def verify_checkpoint(directory: Path, report: dict) -> tuple[float, float]:
    manifest_path = directory / "pilot-checkpoint-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    elapsed, spent = manifest["elapsed_seconds"], manifest["spent_usd"]
    validate_resume(manifest_path, report, elapsed, spent)
    if (manifest.get("format") != "t15-checkpoint-1" or
            type(manifest.get("global_step")) is not int or manifest["global_step"] < 0 or
            manifest.get("effective_train_batch_per_device") != _effective_batch(report) or
            not set(CHECKPOINT_FILES) <= set(manifest.get("files", {}))):
        raise ValueError("T15 checkpoint state manifest is incomplete")
    actual = {str(path.relative_to(directory)) for path in directory.rglob("*") if
              path.is_file() and path.name != "pilot-checkpoint-manifest.json"}
    if actual != set(manifest["files"]):
        raise ValueError("T15 checkpoint file set changed")
    for name in manifest["files"]:
        if (name.startswith("/") or ".." in Path(name).parts or
                _file_sha(directory / name) != manifest["files"][name]):
            raise ValueError("T15 checkpoint file hash mismatch: " + name)
    return elapsed, spent


def _prior_smoke_sha(manifest_path: Path | None, report: dict, route: str) -> str:
    if manifest_path is None or manifest_path.name != "pilot-smoke-manifest.json":
        raise ValueError("T15 full pilot requires a completed bound tiny-smoke manifest")
    saved = json.loads(manifest_path.read_text(encoding="utf-8"))
    prior = saved.get("preflight")
    if not isinstance(prior, dict):
        raise ValueError("T15 tiny smoke preflight is absent")
    try:
        smoke = TinySmokeConfig.model_validate(prior["smoke"])
        selected = prior["smoke_subset"]
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError("T15 tiny smoke subset or step binding is absent") from exc
    original = {key: value for key, value in prior.items()
                if key not in {"execution_scope", "smoke", "smoke_subset",
                               "smoke_reload_prompt_sha256"}}
    trainer = saved.get("trainer")
    adapter = manifest_path.parent / "adapter/adapter_model.safetensors"
    curve = manifest_path.parent / "training-curve.json"
    if (saved.get("execution_scope") != "ENGINEERING_SMOKE_NOT_FULL_PILOT" or
            saved.get("preflight_sha256") != _sha_report(prior) or
            saved.get("route") != route or saved.get("real_model_training") is not True or
            prior.get("execution_scope") != "ENGINEERING_SMOKE_NOT_FULL_PILOT" or
            not isinstance(selected, dict) or
            len(selected.get("train", [])) != smoke.train_samples or
            len(selected.get("validation", [])) != smoke.validation_samples or
            original != report or not isinstance(trainer, dict) or
            not isinstance(trainer.get("reload_generated_tokens"), list) or
            not trainer["reload_generated_tokens"] or
            not adapter.is_file() or not curve.is_file() or
            trainer.get("adapter_model_sha256") != _file_sha(adapter) or
            trainer.get("training_curve_sha256") != _file_sha(curve)):
        raise ValueError("T15 tiny smoke is absent, Toy-only, or bound to different inputs")
    adapter_config_path = manifest_path.parent / "adapter/adapter_config.json"
    if (not adapter_config_path.is_file() or
            trainer.get("adapter_config_sha256") != _file_sha(adapter_config_path)):
        raise ValueError("T15 tiny smoke adapter configuration is absent or changed")
    adapter_config = json.loads(adapter_config_path.read_text(encoding="utf-8"))
    if (not isinstance(adapter_config, dict) or
            adapter_config.get("peft_type") != "LORA" or
            adapter_config.get("task_type") != "CAUSAL_LM" or
            adapter_config.get("r") != prior["config"]["rank"] or
            not isinstance(adapter_config.get("base_model_name_or_path"), str) or
            not adapter_config["base_model_name_or_path"]):
        raise ValueError("T15 tiny smoke LoRA configuration is invalid")
    try:
        from safetensors import safe_open
    except ImportError as exc:
        raise ValueError("T15 smoke adapter verifier needs safetensors") from exc
    try:
        with safe_open(adapter, framework="pt", device="cpu") as tensor_file:
            names = tensor_file.keys()
            if (not any("lora_A" in name for name in names) or
                    not any("lora_B" in name for name in names) or
                    any(not all(size > 0 for size in tensor_file.get_slice(name).get_shape())
                        for name in names)):
                raise ValueError("T15 tiny smoke LoRA tensors are incomplete")
    except Exception as exc:
        raise ValueError("T15 tiny smoke adapter is not valid safetensors") from exc
    curve_data = _read_smoke_curve(curve, smoke.max_steps)
    del curve_data
    reload = trainer.get("reload_binding")
    if (not isinstance(prior.get("model"), dict) or
            not isinstance(prior["model"].get("revision"), str) or
            not prior["model"]["revision"]):
        raise ValueError("T15 tiny smoke model revision is not bound")
    if (reload != {"adapter_model_sha256": trainer["adapter_model_sha256"],
                   "model_revision": prior["model"]["revision"],
                   "tokenizer_sha256": _sha_report(prior["tokenizer"]),
                   "prompt_token_ids_sha256": prior.get("smoke_reload_prompt_sha256"),
                   "validation_sample_id": selected["validation"][0]} or
            not isinstance(prior.get("smoke_reload_prompt_sha256"), str) or
            len(prior["smoke_reload_prompt_sha256"]) != 64 or
            trainer.get("reload_smoke_only_not_quality") is not True or
            any(type(token) is not int or token < 0 or token >= 200_000
                for token in trainer["reload_generated_tokens"]) or
            len(trainer["reload_generated_tokens"]) > 4):
        raise ValueError("T15 tiny smoke reload evidence is not bound to adapter/input")
    return _file_sha(manifest_path)


def _read_smoke_curve(path: Path, max_steps: int) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    history = value.get("history") if isinstance(value, dict) else None
    if (not isinstance(value, dict) or value.get("format") != "t15-training-curve-1" or
            not isinstance(history, list)):
        raise ValueError("T15 tiny smoke training curve format is invalid")
    for metric in ("loss", "eval_loss"):
        if not any(isinstance(row, dict) and type(row.get("step")) is int and
                   1 <= row["step"] <= max_steps and
                   type(row.get(metric)) in (int, float) and math.isfinite(row[metric]) and
                   row[metric] >= 0 for row in history):
            raise ValueError("T15 tiny smoke training and validation curves are incomplete")
    if any(not isinstance(row, dict) or any(type(number) is float and not math.isfinite(number)
                                           for number in row.values()) for row in history):
        raise ValueError("T15 tiny smoke curve contains invalid measurements")
    return value


class NativePilotEngine:
    """Only constructed after full preflight; test engines may replace this class."""

    def __init__(self, model_dir: Path, tokenizer, config: PilotConfig, output_dir: Path):
        self.model_dir, self.tokenizer, self.config, self.output_dir = (
            model_dir, tokenizer, config, output_dir)

    def _load_base(self, report: dict, torch):
        if report.get("model", {}).get("loader") == "qwen35_text_transformers_5_3":
            from .t23_training import load_qwen35_text_model

            return load_qwen35_text_model(self.model_dir, report["model"], torch)
        if report.get("model", {}).get("loader") not in (None, "qwen3_06_auto_4_57"):
            raise ValueError("T15 unknown frozen model loader")
        from transformers import AutoModelForCausalLM

        return AutoModelForCausalLM.from_pretrained(
            self.model_dir, local_files_only=True, trust_remote_code=False,
            torch_dtype=torch.float16)

    def train(self, train_rows: list[dict], validation_rows: list[dict],
              monitor: BudgetMonitor, report: dict, resume_dir: Path | None) -> dict:
        import torch
        from datasets import Dataset
        from transformers import EarlyStoppingCallback, TrainerCallback
        from trl import SFTTrainer

        if not torch.cuda.is_available():
            raise ValueError("T15 real pilot requires an available CUDA training GPU")
        torch.cuda.reset_peak_memory_stats()
        smoke = report.get("smoke")
        args, adapter = trainer_configuration(
            self.config, self.output_dir, fp16=True,
            smoke_steps=smoke["max_steps"] if smoke else None,
            target_modules=tuple(report["model"]["lora_target_modules"])
            if report.get("model", {}).get("loader") == "qwen35_text_transformers_5_3"
            else None)
        model = self._load_base(report, torch)
        model.to("cuda")

        def dataset(rows):
            return Dataset.from_list([{key: value for key, value in item.items()
                                       if key in {"input_ids", "attention_mask", "labels"}}
                                      for item in rows])

        class Guard(TrainerCallback):
            def on_log(self, args, state, control, logs=None, **kwargs):
                for name in ("loss", "eval_loss"):
                    if logs and name in logs:
                        monitor.check(loss=logs[name], gpu_bytes=torch.cuda.max_memory_allocated())

            def on_step_end(self, args, state, control, **kwargs):
                if not monitor.check(gpu_bytes=torch.cuda.max_memory_allocated()):
                    control.should_save = True
                    control.should_training_stop = True
                return control

            def on_save(self, args, state, control, **kwargs):
                write_checkpoint_manifest(Path(args.output_dir) / f"checkpoint-{state.global_step}",
                                          report, monitor, state.global_step)

        callbacks = [Guard()]
        if smoke is None:
            callbacks.append(EarlyStoppingCallback(
                early_stopping_patience=self.config.early_stopping_patience))
        trainer = SFTTrainer(model=model, args=args, peft_config=adapter,
                             train_dataset=dataset(train_rows),
                             eval_dataset=dataset(validation_rows), processing_class=self.tokenizer,
                             data_collator=lambda rows: pad_masked_batch(rows,
                                 self.tokenizer.pad_token_id or self.tokenizer.eos_token_id),
                             callbacks=callbacks)
        result = trainer.train(resume_from_checkpoint=str(resume_dir) if resume_dir else None)
        if monitor.exhausted or not monitor.check(gpu_bytes=torch.cuda.max_memory_allocated()):
            raise ValueError("T15 runtime or spend budget exhausted; resume from bound checkpoint")
        metrics = {name: value for name, value in result.metrics.items()
                   if type(value) in (int, float, str) and
                   (not isinstance(value, float) or math.isfinite(value))}
        if any(type(value) is float and not math.isfinite(value)
               for value in result.metrics.values()):
            raise ValueError("T15 nonfinite trainer metric")
        history = trainer.state.log_history
        if any(type(value) is float and not math.isfinite(value)
               for row in history for value in row.values()):
            raise ValueError("T15 nonfinite training curve")
        history_path = self.output_dir / "training-curve.json"
        _atomic_json(history_path, {"format": "t15-training-curve-1", "history": history})
        adapter_dir = self.output_dir / "adapter"
        trainer.model.save_pretrained(adapter_dir, safe_serialization=True)
        del trainer, model
        torch.cuda.empty_cache()
        base = self._load_base(report, torch).to("cuda")
        from peft import PeftModel

        reloaded = PeftModel.from_pretrained(base, adapter_dir)
        reloaded.eval()
        prompt = validation_rows[0]["input_ids"][:validation_rows[0]["prefix_tokens"]]
        prompt_sha = _sha_report(prompt)
        ids = torch.tensor([prompt], device="cuda")
        with torch.inference_mode():
            output = reloaded.generate(ids, max_new_tokens=4, do_sample=False,
                                       pad_token_id=self.tokenizer.eos_token_id)
        if output.shape[-1] <= ids.shape[-1]:
            raise ValueError("T15 reloaded adapter did not generate a token")
        monitor.check(gpu_bytes=torch.cuda.max_memory_allocated())
        adapter_sha = _file_sha(adapter_dir / "adapter_model.safetensors")
        result = {"metrics": metrics, "adapter_model_sha256": adapter_sha,
            "adapter_config_sha256": _file_sha(adapter_dir / "adapter_config.json"),
            "training_curve_sha256": _file_sha(history_path),
            "reload_generated_tokens": output[0, ids.shape[-1]:].tolist(),
            "reload_binding": {"adapter_model_sha256": adapter_sha,
                               "model_revision": report["model"]["revision"],
                               "tokenizer_sha256": _sha_report(report["tokenizer"]),
                               "prompt_token_ids_sha256": prompt_sha,
                               "validation_sample_id": report.get("smoke_subset", {}).get(
                                   "validation", [None])[0]},
            "reload_smoke_only_not_quality": True}
        del reloaded, base
        torch.cuda.empty_cache()
        return result


def run_pilot(*, pack_dirs: dict[str, Path], gold_dir: Path, baseline_dir: Path,
              tokenizer_dir: Path, environment: Path, budget_file: Path, config: PilotConfig,
              route: str, output_root: Path, version: str, resume_dir: Path | None = None,
              smoke: TinySmokeConfig | None = None,
              prior_smoke_manifest: Path | None = None,
              preflight_fn=preflight, tokenizer_loader=load_pinned_tokenizer,
              engine_factory=None, clock: Callable[[], float] = time.monotonic,
              mask_fn=mask_assistant_answer,
              execution_guard: Callable[[dict, Path, Path | None], ContextManager] | None = None
              ) -> dict:
    """Preflight first, then train only chosen route's train/validation rows."""
    if route not in {"direct", "layered"} or not version or any(char not in
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-" for char in version):
        raise ValueError("T15 route or version is invalid")
    report = preflight_fn(pack_dirs, gold_dir, baseline_dir, tokenizer_dir,
                          environment, budget_file, config)
    if smoke is None and engine_factory is None:
        report = {**report, "prior_smoke_manifest_sha256": _prior_smoke_sha(
            prior_smoke_manifest, report, route)}
    elif prior_smoke_manifest is not None:
        raise ValueError("T15 prior tiny smoke manifest applies only to a full real pilot")
    if smoke is not None:
        report = {**report, "execution_scope": "ENGINEERING_SMOKE_NOT_FULL_PILOT",
                  "smoke": smoke.model_dump()}
    target = output_root / version
    final_name = "pilot-smoke-manifest.json" if smoke is not None else "pilot-run-manifest.json"
    if (target / "pilot-run-manifest.json").exists() or (target / "pilot-smoke-manifest.json").exists():
        raise FileExistsError("T15 completed pilot version already exists")
    if resume_dir is None and target.exists():
        raise FileExistsError("T15 pilot version already exists; explicit resume required")
    if resume_dir is not None and (not target.is_dir() or
            resume_dir.resolve().parent != target.resolve()):
        raise ValueError("T15 resume checkpoint must belong to this pilot version")
    pack_manifest, pack_rows, pack_sha = _snapshot(pack_dirs[route])
    del pack_manifest
    if pack_sha != report["pack_manifest_sha256"][route]:
        raise ValueError("T11 pack changed after T15 preflight")
    if smoke is not None:
        def selected(rows: list[dict], count: int) -> list[dict]:
            return sorted(rows, key=lambda item: item.get("sample_id") or _sha_report(
                item["messages"]))[:count]

        pack_rows["train.jsonl"] = selected(pack_rows["train.jsonl"], smoke.train_samples)
        pack_rows["validation.jsonl"] = selected(pack_rows["validation.jsonl"],
                                                 smoke.validation_samples)
        if (len(pack_rows["train.jsonl"]) != smoke.train_samples or
                len(pack_rows["validation.jsonl"]) != smoke.validation_samples):
            raise ValueError("T15 tiny smoke subset lacks the frozen train/validation count")
        report["smoke_subset"] = {split: [item.get("sample_id") or _sha_report(item["messages"])
                                          for item in pack_rows[f"{split}.jsonl"]]
                                  for split in ("train", "validation")}
    tokenizer, provenance = tokenizer_loader(tokenizer_dir, environment)
    if provenance != report["tokenizer"]:
        raise ValueError("T15 tokenizer changed after preflight")
    train_rows = [mask_fn(tokenizer, item["messages"], config.max_context_tokens)
                  for item in pack_rows["train.jsonl"]]
    validation_rows = [mask_fn(tokenizer, item["messages"], config.max_context_tokens)
                       for item in pack_rows["validation.jsonl"]]
    if not train_rows or not validation_rows:
        raise ValueError("T15 train and validation splits must both be nonempty")
    if smoke is not None:
        prefix = validation_rows[0]["input_ids"][:validation_rows[0]["prefix_tokens"]]
        report["smoke_reload_prompt_sha256"] = _sha_report(prefix)
    previous_elapsed, previous_spent = (verify_checkpoint(resume_dir, report)
                                         if resume_dir else (0.0, 0.0))
    previous_peak = 0
    if resume_dir:
        checkpoint_state = json.loads((resume_dir / "pilot-checkpoint-manifest.json").read_text())
        previous_peak = checkpoint_state.get("peak_gpu_memory_bytes")
        if type(previous_peak) is not int or previous_peak < 0:
            raise ValueError("T15 checkpoint peak GPU memory is invalid")
    budget_state_file = target / "pilot-budget-state.json"
    if resume_dir and budget_state_file.is_file():
        saved_state = json.loads(budget_state_file.read_text(encoding="utf-8"))
        if (saved_state.get("format") != "t15-budget-state-1" or
                saved_state.get("preflight_sha256") != _sha_report(report)):
            raise ValueError("T15 accumulated budget belongs to another run")
        for name in ("elapsed_seconds", "spent_usd"):
            BudgetMonitor._valid(saved_state.get(name), name)
        peak = saved_state.get("peak_gpu_memory_bytes")
        if type(peak) is not int or peak < 0:
            raise ValueError("T15 accumulated peak GPU memory is invalid")
        previous_elapsed = max(previous_elapsed, saved_state["elapsed_seconds"])
        previous_spent = max(previous_spent, saved_state["spent_usd"])
        previous_peak = max(previous_peak, peak)
        validate_resume(resume_dir / "pilot-checkpoint-manifest.json", report,
                        previous_elapsed, previous_spent)
    guard = execution_guard(report, target, resume_dir) if execution_guard else nullcontext()
    with guard:
        if resume_dir is None:
            target.mkdir(parents=True)
        monitor = BudgetMonitor(report, elapsed_seconds=previous_elapsed,
                                spent_usd=previous_spent, peak_gpu_bytes=previous_peak, clock=clock,
                                sink=lambda elapsed, spent, peak: _budget_state(
                                    budget_state_file, report, elapsed, spent, peak))
        if not monitor.check():
            raise ValueError("T15 frozen pilot budget is already exhausted")
        try:
            engine = (engine_factory or NativePilotEngine)(tokenizer_dir, tokenizer, config, target)
            outcome = engine.train(train_rows, validation_rows, monitor, report, resume_dir)
        except BaseException:
            # A failed constructor/step still consumes wall time and spend before the next resume.
            # Keep the original failure if the ledger itself cannot be written.
            try:
                monitor.check()
            except Exception:
                pass
            raise
        if monitor.exhausted or not monitor.check():
            raise ValueError("T15 pilot budget exhausted before final artifact")
        elapsed, spent = monitor.totals()
        final = {"pilot_version": report["pilot_version"], "version": version, "route": route,
                 "execution_scope": report.get("execution_scope", "FULL_PILOT"),
                 "preflight": report, "preflight_sha256": _sha_report(report),
                 "elapsed_seconds": elapsed, "spent_usd": spent,
                 "peak_gpu_memory_bytes": monitor.peak_gpu_bytes,
                 "train_rows": len(train_rows), "validation_rows": len(validation_rows),
                 "effective_train_batch_per_device": _effective_batch(report),
                 "test_or_gold_used_for_tuning": False, "trainer": outcome,
                 "real_model_training": engine_factory is None}
        _atomic_json(target / final_name, final)
        return final
