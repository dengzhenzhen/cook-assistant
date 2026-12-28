"""Execute one real, route-specific T17 artifact on frozen Gold, before human audit."""

from __future__ import annotations

import hashlib
import os
import re
import socket
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from .evaluation import BaselineConfig, evaluate_one, summarize
from .metrics_provenance import rules_provenance
from .native_baseline import PinnedNativeTextRunner
from .pilot_training import _file_sha
from .split_pack import _gold_snapshot, _record_text, load_pinned_tokenizer
from .t17_export import EXPORT_VERSION, _artifact, _json, _read
from .t17_regression import _expected_artifact
from .training_protocol import PROMPT_SHA256

RUN_VERSION = "t17-stage-run-1"
STAGES = {"adapter", "merged", "f16", "q8_0", "q5_k_m", "q4_k_m"}


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _render_gguf_prompt(tokenizer, chat: list[dict], *,
                        model: str = "Qwen/Qwen3-0.6B") -> tuple[str, list[int]]:
    """Render the same Qwen non-thinking chat for the server and audit replay."""
    kwargs = {"add_generation_prompt": True}
    if model == "Qwen/Qwen3-0.6B":
        kwargs["enable_thinking"] = False
    elif model != "Qwen/Qwen3.5-0.8B":
        raise ValueError("T17/T23 GGUF tokenizer has no verified text template")
    prompt = tokenizer.apply_chat_template(chat, tokenize=False, **kwargs)
    token_ids = tokenizer.apply_chat_template(chat, tokenize=True, **kwargs)
    from .t23_training import _ids

    token_ids = _ids(token_ids)
    if not isinstance(prompt, str) or not prompt:
        raise ValueError("T17 tokenizer did not render a text prompt and token IDs")
    return prompt, token_ids


class _HFStageRunner(PinnedNativeTextRunner):
    """Use the T23 bounded native inference worker with a T17 stage model."""

    def __init__(self, config: BaselineConfig, model_dir: Path, export_dir: Path,
                 stage: str, manifest: dict):
        self.config = config
        self.model_dir = model_dir
        self.export_dir = export_dir
        self.stage = stage
        self.manifest = manifest
        self.profile = {"max_prompt_tokens": 4096}
        self._injected = False
        self.model = None
        self.tokenizer = None
        self.torch = None

    def __enter__(self):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        torch.set_num_threads(1)
        source = self.model_dir if self.stage == "adapter" else self.export_dir / "merged_hf"
        self.tokenizer = AutoTokenizer.from_pretrained(source, local_files_only=True,
                                                       trust_remote_code=False)
        self.model = AutoModelForCausalLM.from_pretrained(source, local_files_only=True,
            trust_remote_code=False, torch_dtype=torch.float32)
        if self.stage == "adapter":
            from peft import PeftModel

            self.model = PeftModel.from_pretrained(self.model,
                self.export_dir / "adapter_snapshot", is_trainable=False)
        self.model.eval()
        self.torch = torch
        return self

    def __exit__(self, *_exc):
        self.model = None
        self.tokenizer = None


class _GGUFStageRunner:
    """Own a loopback llama-server and send rendered non-thinking prompts to /completion."""

    def __init__(self, config: BaselineConfig, model_dir: Path, artifact: Path,
                 server: Path, output_root: Path):
        self.config = config
        self.model_dir = model_dir
        self.artifact = artifact
        self.server = server
        self.output_root = output_root
        self.process = None

    def __enter__(self):
        from transformers import AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(self.model_dir, local_files_only=True,
                                                       trust_remote_code=False)
        with socket.socket() as address:
            address.bind(("127.0.0.1", 0))
            port = address.getsockname()[1]
        self.endpoint = f"http://127.0.0.1:{port}"
        self._log_dir = tempfile.TemporaryDirectory(prefix="t17-server-", dir=self.output_root)
        self._log = open(Path(self._log_dir.name) / "server.log", "wb")
        argv = [str(self.server), "--model", str(self.artifact), "--host", "127.0.0.1",
                "--port", str(port), "--ctx-size", "8192", "--threads", "1", "--no-webui",
                "--reasoning", "off", "--reasoning-format", "none"]
        self.process = subprocess.Popen(argv, stdout=self._log, stderr=subprocess.STDOUT,
            env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
        self.client = httpx.Client(trust_env=False, follow_redirects=False)
        deadline = time.monotonic() + 120
        try:
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError("T17 local llama-server exited during startup")
                try:
                    response = self.client.get(self.endpoint + "/health", timeout=1)
                    if response.status_code == 200:
                        return self
                except httpx.HTTPError:
                    pass
                time.sleep(0.25)
            raise TimeoutError("T17 local llama-server startup timed out")
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_exc):
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if hasattr(self, "client"):
            self.client.close()
        if hasattr(self, "_log"):
            self._log.close()
        if hasattr(self, "_log_dir"):
            self._log_dir.cleanup()

    def __call__(self, chat: list[dict], route: str, case_id: str) -> dict:
        del route, case_id
        start = time.monotonic()
        try:
            prompt, ids = _render_gguf_prompt(self.tokenizer, chat, model=self.config.model)
            if len(ids) + self.config.max_tokens > 8192:
                raise ValueError("T17 prompt and answer exceed 8192 token context")
            response = self.client.post(self.endpoint + "/completion", json={
                "prompt": prompt, "n_predict": self.config.max_tokens,
                "temperature": 0, "seed": self.config.seed, "stream": False},
                timeout=self.config.timeout_seconds)
            response.raise_for_status()
            body = response.json()
            server_prompt = body.get("prompt")
            if not isinstance(server_prompt, str) or server_prompt != prompt:
                raise ValueError("llama-server processed a different prompt than requested")
            content = body["content"]
            if not isinstance(content, str):
                raise ValueError("llama-server returned no text")
            if body.get("truncated") is True:
                raise ValueError("llama-server truncated the prompt or generation")
            evaluated = body["tokens_evaluated"]
            predicted = body["tokens_predicted"]
            if (type(evaluated) is not int or evaluated < 0 or
                    type(predicted) is not int or predicted < 0):
                raise ValueError("llama-server token counts are invalid")
            return {"content": content, "response_model": self.config.model,
                    "usage": {"prompt_tokens": evaluated,
                              "completion_tokens": predicted,
                              "total_tokens": evaluated + predicted},
                    "finish_reason": "stop" if body.get("stop_type") == "eos" else
                        "length" if body.get("stop_type") == "limit" else "unknown",
                    "execution": {"model_messages_sha256": _sha(_json(chat)),
                                  "prompt_sha256": _sha(prompt.encode()),
                                  "server_prompt_sha256": _sha(server_prompt.encode()),
                                  "prompt_token_count_local": len(ids)},
                    "latency_ms": round((time.monotonic() - start) * 1000, 3)}
        except httpx.TimeoutException:
            return {"error": "timeout", "latency_ms": round((time.monotonic() - start) * 1000, 3)}
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            return {"error": "inference_failed", "error_detail": str(error)[:300],
                    "latency_ms": round((time.monotonic() - start) * 1000, 3)}


def run_stage(*, stage: str, database: Path, gold_dir: Path, export_dir: Path,
              model_dir: Path, environment: Path, baseline: BaselineConfig, server: Path | None,
              output_root: Path, version: str, runner_factory=None) -> dict:
    """Create a single-route report; injected runners are visibly simulated."""
    if stage not in STAGES or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid T17 stage or report version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T17 stage report version exists")
    manifest = _read(export_dir / "manifest.json")
    if manifest.get("export_version") != EXPORT_VERSION:
        raise ValueError("T17 export manifest is absent")
    route = manifest.get("route")
    binding = manifest.get("inference_binding")
    if route not in {"direct", "layered"} or not isinstance(binding, dict) or (
            binding.get("model_input_policy") != "request_only_base" or
            binding.get("prompt_sha256") != PROMPT_SHA256 or
            baseline.model != manifest["model"]["repo"] or
            baseline.model_revision != binding.get("base_model_revision") or
            baseline.input_policy != "request_only_base"):
        raise ValueError("T17 report differs from frozen route and base prompt")
    decoding = {key: getattr(baseline, key) for key in (
        "temperature", "seed", "max_tokens", "timeout_seconds")}
    if (_sha(_json(decoding)) != binding.get("decoding_sha256") or
            baseline.temperature != 0):
        raise ValueError("T17 report decoding differs from frozen T16")
    if any(_file_sha(model_dir / name) != item["sha256"] for name, item in
           manifest["model"]["files"].items()):
        raise ValueError("T17 pinned base model changed")
    gold, _, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
    if manifest.get("gold_manifest_sha256") != gold_sha or len(gold) < 300:
        raise ValueError("T17 report requires same real frozen Gold with at least 300 cases")
    _, tokenizer_pin = load_pinned_tokenizer(model_dir, environment)
    if _sha(_json(tokenizer_pin)) != binding.get("tokenizer_sha256"):
        raise ValueError("T17 tokenizer differs from frozen T16 inference")
    artifact_sha = _expected_artifact(export_dir, manifest, stage)
    if stage == "adapter":
        adapter = export_dir / "adapter_snapshot"
        if any(_file_sha(adapter / name) != item["sha256"] for name, item in
               manifest["adapter"]["files"].items()):
            raise ValueError("T17 route adapter snapshot changed")
    elif stage == "merged":
        if any(_file_sha(export_dir / "merged_hf" / name) != item["sha256"]
               for name, item in manifest["merged_hf"].items()):
            raise ValueError("T17 merged model changed")
    if stage not in {"adapter", "merged"}:
        if server is None or _artifact(server)["sha256"] != manifest["converter"][
                "server_sha256"]:
            raise ValueError("T17 llama-server is not the pinned local executable")
    if not database.is_file():
        raise ValueError("T17 source database is absent")
    connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        gold_sources = [_record_text(row, connection)[0] for row in gold]
    finally:
        connection.close()
    input_sources = [row["request"]["text"] if row["request"]["mode"] == "extract_text"
                     else None for row in gold]
    scope = "SIMULATED" if runner_factory is not None else "REAL_LOCAL_EXECUTION"
    output_root.mkdir(parents=True, exist_ok=True)
    if runner_factory is None:
        if stage in {"adapter", "merged"}:
            def runner_factory():
                return _HFStageRunner(baseline, model_dir, export_dir, stage, manifest)
        else:
            artifact = export_dir / f"{stage}.gguf"
            def runner_factory():
                return _GGUFStageRunner(baseline, model_dir, artifact, server, output_root)
    with runner_factory() as runner:
        rows = [evaluate_one(row, source, route, runner, gold_source_text=truth,
                             input_policy="request_only_base")
                for row, source, truth in zip(gold, input_sources, gold_sources, strict=True)]
    if (_gold_snapshot(gold_dir)[3] != gold_sha or
            _expected_artifact(export_dir, _read(export_dir / "manifest.json"), stage) != artifact_sha):
        raise ValueError("T17 frozen inputs or stage artifact changed during inference")
    for row, reference in zip(rows, gold, strict=True):
        row["request"] = reference["request"]
    target.mkdir()
    data = b"".join(_json({key: value for key, value in row.items() if not key.startswith("_")})
                    + b"\n" for row in rows)
    (target / f"{route}.jsonl").write_bytes(data)
    execution = {"stage": stage, "route": route, "evidence_scope": scope,
                 "model_dir": str(model_dir.resolve()),
                 "artifact_sha256": artifact_sha, "model_revision": baseline.model_revision,
                 "non_thinking": True, "backend": "transformers_native_text" if stage in
                 {"adapter", "merged"} else "llama_server_local",
                 "decoding_sha256": binding["decoding_sha256"],
                 "prompt_sha256": binding["prompt_sha256"],
                 "tokenizer_sha256": binding["tokenizer_sha256"],
                 "runner_sha256": _file_sha(Path(__file__))}
    result = {"evaluation_version": RUN_VERSION, "version": version,
              "rules_provenance": rules_provenance(), "gold_version": gold_manifest["version"],
              "gold_manifest_sha256": gold_sha, "case_count": len(gold),
              "files": {f"{route}.jsonl": {"sha256": _sha(data), "count": len(rows)}},
              "t17_execution": execution,
              "source_review_status": "HUMAN_AUDIT_PENDING",
              "summary": summarize(rows, dataset_version=gold_manifest["version"],
                                   config=execution)}
    (target / "manifest.json").write_bytes(_json(result) + b"\n")
    return result
