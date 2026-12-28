"""Pinned, local text generation for T23 baselines; never infer server template policy."""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import signal
import threading
import time
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path

from .evaluation import BaselineConfig
from .model_comparison import MODELS
from .pilot_training import _file_sha


def _sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def native_input(tokenizer, messages: list[dict], *, model: str) -> tuple[list[int], dict]:
    """Use the model-specific chat-template policy for the *actual* generated tokens."""
    if model not in MODELS.values():
        raise ValueError("T23 model has no verified native text policy")
    kwargs = {"tokenize": True, "add_generation_prompt": True}
    policy = "qwen3_enable_thinking_false" if model == MODELS["strict_0_6b"] else (
        "qwen3_5_default_text_template")
    if model == MODELS["strict_0_6b"]:
        kwargs["enable_thinking"] = False
    encoded = tokenizer.apply_chat_template(messages, **kwargs)
    if isinstance(encoded, Mapping):
        encoded = encoded.get("input_ids")
    if (not isinstance(encoded, list) or not encoded or
            any(type(token) is not int for token in encoded)):
        raise ValueError("T23 native tokenizer did not produce token IDs")
    evidence = {"model_messages_sha256": _sha(messages),
                "prompt_token_ids_sha256": _sha(encoded),
                "prompt_token_count": len(encoded), "template_policy": policy}
    return encoded, evidence


@contextmanager
def _toy_deadline(seconds: float):
    """Interrupt injected Toy calls; production uses a killable process instead."""
    if threading.current_thread() is not threading.main_thread() or not hasattr(signal, "setitimer"):
        raise ValueError("T23 injected runner requires a main-thread POSIX timer")
    previous_handler = signal.getsignal(signal.SIGALRM)
    previous_timer = signal.getitimer(signal.ITIMER_REAL)
    if previous_timer[0] > 0:
        raise ValueError("T23 injected runner cannot replace an active process timer")

    def expired(_signum, _frame):
        raise TimeoutError("T23 native inference deadline exceeded")

    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL, *previous_timer)


def _native_worker(runner, chat: list[dict], sender) -> None:
    try:
        sender.send(runner._run_case(chat))
    except Exception as exc:
        sender.send({"error": "inference_failed", "error_detail": str(exc)[:300]})
    finally:
        sender.close()


class PinnedNativeTextRunner:
    """Model loading occurs only after run_baseline has verified frozen Gold."""

    def __init__(self, config: BaselineConfig, *, model_dir: Path, profile: dict,
                 environment: dict, tokenizer=None, model=None, torch_module=None):
        if (config.model not in MODELS.values() or profile.get("repo") != config.model or
                profile.get("revision") != config.model_revision or
                profile.get("compatibility_status") != "locally_verified" or
                config.temperature != 0):
            raise ValueError("T23 native baseline profile differs from pinned model")
        self.config, self.model_dir, self.profile = config, model_dir, profile
        self.environment = environment
        self.tokenizer, self.model, self.torch = tokenizer, model, torch_module
        self._injected = tokenizer is not None or model is not None or torch_module is not None
        self.execution_provenance = {
            "status": "VERIFIED_NATIVE_TEXT_EXECUTION", "backend": "transformers_native_text",
            "timeout_policy": "toy_posix_timer" if self._injected else "per_case_fork_kill",
            "runner_sha256": _file_sha(Path(__file__)),
            "model": config.model, "revision": config.model_revision,
            "profile_sha256": _sha(profile),
            "template_policy": ("qwen3_enable_thinking_false" if config.model ==
                                MODELS["strict_0_6b"] else "qwen3_5_default_text_template"),
            "tokenizer_config_sha256": profile["tokenizer_config_sha256"],
            "chat_template_sha256": profile["chat_template_sha256"],
        }

    def __enter__(self):
        if self.tokenizer is not None or self.model is not None or self.torch is not None:
            if any(value is None for value in (self.tokenizer, self.model, self.torch)):
                raise ValueError("T23 injected native test runner is incomplete")
            return self
        import torch
        import transformers
        from transformers import AutoModelForCausalLM, AutoTokenizer

        # The supported CPU fork path must not inherit an active multi-thread pool.
        torch.set_num_threads(1)

        profile = self.profile
        if (_file_sha(self.model_dir / "tokenizer_config.json") !=
                profile["tokenizer_config_sha256"]):
            raise ValueError("T23 native tokenizer hash differs from profile")
        if self.config.model == MODELS["strict_0_6b"]:
            pin = self.environment["student"]
            if (pin["revision"] != profile["revision"] or
                    _file_sha(self.model_dir / "config.json") != pin["config_sha256"] or
                    _file_sha(self.model_dir / "model.safetensors") !=
                    pin["model_safetensors_sha256"]):
                raise ValueError("T23 Qwen3-0.6B weights differ from T02 pin")
            model = AutoModelForCausalLM.from_pretrained(
                self.model_dir, local_files_only=True, trust_remote_code=False,
                torch_dtype=torch.float32)
        else:
            from transformers import Qwen3_5ForCausalLM, Qwen3_5TextConfig

            if transformers.__version__ != "5.3.0":
                raise ValueError("T23 Qwen3.5 native text runner needs comparison lock 5.3.0")
            for name, field in (("config.json", "config_sha256"),
                                ("model.safetensors-00001-of-00001.safetensors",
                                 "model_safetensors_sha256")):
                if _file_sha(self.model_dir / name) != profile[field]:
                    raise ValueError("T23 Qwen3.5 text artifact hash mismatch: " + name)
            configuration = json.loads((self.model_dir / "config.json").read_text())
            text_config = Qwen3_5TextConfig.from_dict(configuration["text_config"])
            model, load = Qwen3_5ForCausalLM.from_pretrained(
                self.model_dir, config=text_config, local_files_only=True,
                trust_remote_code=False, dtype=torch.float32,
                output_loading_info=True, low_cpu_mem_usage=True)
            if load.get("missing_keys") or load.get("unexpected_keys") or hasattr(model, "visual"):
                raise ValueError("T23 native text-only weight mapping is incomplete")
        tokenizer = AutoTokenizer.from_pretrained(self.model_dir, local_files_only=True,
                                                   trust_remote_code=False)
        if hashlib.sha256(tokenizer.chat_template.encode()).hexdigest() != profile[
                "chat_template_sha256"]:
            raise ValueError("T23 native chat template hash mismatch")
        model.eval()
        self.tokenizer, self.model, self.torch = tokenizer, model, torch
        self.execution_provenance["transformers_version"] = transformers.__version__
        self.execution_provenance["text_class"] = type(model).__name__
        return self

    def __exit__(self, *_exc):
        self.model = None

    def __call__(self, chat: list[dict], route: str, case_id: str) -> dict:
        del route, case_id
        started = time.monotonic()
        if self._injected:
            try:
                with _toy_deadline(self.config.timeout_seconds):
                    return self._run_case(chat)
            except TimeoutError:
                return {"error": "timeout", "error_detail": "native Toy deadline exceeded",
                        "latency_ms": round((time.monotonic() - started) * 1000, 3)}
        if "fork" not in multiprocessing.get_all_start_methods():
            raise ValueError("T23 native baseline requires POSIX fork for bounded CPU calls")
        receiver, sender = multiprocessing.get_context("fork").Pipe(duplex=False)
        process = multiprocessing.get_context("fork").Process(
            target=_native_worker, args=(self, chat, sender), daemon=True)
        process.start()
        sender.close()
        remaining = max(0.0, self.config.timeout_seconds - (time.monotonic() - started))
        try:
            result = receiver.recv() if receiver.poll(remaining) else None
        except EOFError:
            result = None
        remaining = max(0.0, self.config.timeout_seconds - (time.monotonic() - started))
        process.join(remaining)
        if process.is_alive():
            process.kill()
            process.join(timeout=1)
            receiver.close()
            if process.is_alive():
                raise RuntimeError("T23 native worker could not be terminated")
            return {"error": "timeout", "error_detail": "native process deadline exceeded",
                    "latency_ms": round((time.monotonic() - started) * 1000, 3)}
        if result is None:
            result = {
                "error": "inference_failed", "error_detail": "native worker exited without result"}
        receiver.close()
        result["latency_ms"] = round((time.monotonic() - started) * 1000, 3)
        return result

    def _run_case(self, chat: list[dict]) -> dict:
        started = time.monotonic()
        ids, evidence = native_input(self.tokenizer, chat, model=self.config.model)
        if len(ids) > self.profile["max_prompt_tokens"]:
            return {"error": "inference_failed", "error_detail": "prompt exceeds native limit",
                    "execution": evidence, "latency_ms": round((time.monotonic() - started) * 1000, 3)}
        tensor = self.torch.tensor([ids])
        try:
            with self.torch.inference_mode():
                output = self.model.generate(tensor, max_new_tokens=self.config.max_tokens,
                                             do_sample=False, attention_mask=self.torch.ones_like(tensor),
                                             pad_token_id=self.tokenizer.eos_token_id)
        except RuntimeError as exc:
            return {"error": "inference_failed", "error_detail": str(exc)[:300],
                    "execution": evidence,
                    "latency_ms": round((time.monotonic() - started) * 1000, 3)}
        generated = output[0, len(ids):].tolist()
        answer = self.tokenizer.decode(generated, skip_special_tokens=True)
        if "<think>" in answer.lower() or "</think>" in answer.lower():
            return {"error": "inference_failed", "error_detail": "reasoning text emitted",
                    "execution": evidence, "latency_ms": round((time.monotonic() - started) * 1000, 3)}
        stopped = bool(generated and generated[-1] == self.tokenizer.eos_token_id)
        return {"content": answer, "response_model": self.config.model,
                "usage": {"prompt_tokens": len(ids), "completion_tokens": len(generated),
                          "total_tokens": len(ids) + len(generated)},
                "finish_reason": "stop" if stopped else "length" if len(generated) >= (
                    self.config.max_tokens) else "unknown",
                "execution": evidence,
                "latency_ms": round((time.monotonic() - started) * 1000, 3)}
