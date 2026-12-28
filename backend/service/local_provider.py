"""Guarded local llama.cpp recipe inference; no deployment is approved by this module."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import secrets
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .completion_json import strict_completion_json as _strict_completion_json
from .schemas import Recipe
from .deepseek import AIError


class LocalInferenceError(AIError):
    def __init__(self, code: str, message: str, *, status: str = "failed"):
        super().__init__(message)
        self.code = code
        self.status = status


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _loopback_url(value: str) -> str:
    parsed = urlsplit(value)
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
    except ValueError as error:
        raise ValueError("local inference endpoint must be numeric loopback") from error
    if (parsed.scheme != "http" or not address.is_loopback or not parsed.port or
            parsed.username or parsed.password or parsed.query or parsed.fragment or
            parsed.path not in ("", "/")):
        raise ValueError("local inference endpoint must be plain loopback HTTP origin")
    return value.rstrip("/")


def load_release(path: Path) -> dict:
    """Bind an external human release declaration to existing frozen evidence bytes."""
    release = json.loads(path.read_text(encoding="utf-8"))
    if (release.get("version") != "t20-release-1" or
            release.get("status") != "approved_for_runtime" or
            release.get("route") not in ("direct", "layered") or
            release.get("candidate") not in ("finetuned", "finetuned_rag") or
            not isinstance(release.get("reviewer_id"), str) or
            not release["reviewer_id"].strip() or
            not isinstance(release.get("approval_statement"), str) or
            not release["approval_statement"].strip()):
        raise ValueError("T20 release declaration incomplete")
    try:
        approved = datetime.fromisoformat(release["approved_at"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("T20 approval time invalid") from error
    if approved.tzinfo is None:
        raise ValueError("T20 approval time needs timezone")
    evidence = release.get("evidence")
    required = {"t16_final_spec", "t16_final_matrix", "t16_final_assessment",
                "t16_validation_freeze", "t18_target_report",
                "t01_frozen_budget", "t13_index_manifest", "model_gguf",
                "tokenizer_config", "environment_lock", "catalog", "t14_routing_config"}
    if not isinstance(evidence, dict) or set(evidence) != required:
        raise ValueError("T20 release needs complete frozen evidence")
    from recipe_distillation.metrics_provenance import rules_provenance
    from recipe_distillation.rag_routing import CONTEXT_PROMPT_SHA256

    if (release.get("rules_sha256") != rules_provenance()["sha256"] or
            release.get("routing_prompt_sha256") != CONTEXT_PROMPT_SHA256):
        raise ValueError("T20 release rules or prompt differ from current implementation")
    verified = {}
    for name, item in evidence.items():
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(
                item.get("sha256"), str):
            raise ValueError("T20 evidence path/hash invalid")
        file = Path(item["path"])
        if not file.is_file() or _sha(file) != item["sha256"]:
            raise ValueError("T20 evidence changed: " + name)
        verified[name] = file
    from recipe_distillation.ablation import assess_final, compare
    from recipe_distillation.t18_benchmark import verify_target_report

    assessment = json.loads(verified["t16_final_assessment"].read_text())
    freeze = json.loads(verified["t16_validation_freeze"].read_text())
    try:
        matrix = json.loads(verified["t16_final_matrix"].read_text())
        spec = json.loads(verified["t16_final_spec"].read_text())
        if compare(spec) != matrix or assess_final(matrix, freeze) != assessment:
            raise ValueError("T16 release assessment differs from recomputed evidence")
        cpu = verify_target_report(verified["t18_target_report"], verified["t01_frozen_budget"],
                                   verified["model_gguf"])
        export_dir = Path(cpu["config"]["t17_export_dir"])
        export = json.loads((export_dir / "manifest.json").read_text())
        selection = export["selection"]
        if (export.get("route") != release["route"] or
                any(selection.get(key) != evidence[name]["sha256"] for key, name in (
                    ("final_spec_sha256", "t16_final_spec"),
                    ("matrix_sha256", "t16_final_matrix"),
                    ("assessment_sha256", "t16_final_assessment"),
                    ("freeze_sha256", "t16_validation_freeze")))):
            raise ValueError("T20 T17 export does not match the chosen T16 evidence")
    except (KeyError, OSError, TypeError) as error:
        raise ValueError("T20 upstream release evidence is incomplete") from error
    budget = json.loads(verified["t01_frozen_budget"].read_text())
    index = json.loads(verified["t13_index_manifest"].read_text())
    if (assessment.get("status") != "HUMAN_DECISION_REQUIRED" or assessment.get("blockers") or
            assessment.get("candidate") != release["candidate"] or
            freeze.get("candidate") != release["candidate"] or
            cpu.get("status") != "REVIEW_REQUIRED_TARGET_MEASURED" or
            cpu.get("scope") != "target_candidate" or
            cpu.get("model_sha256") != evidence["model_gguf"]["sha256"] or
            budget.get("status") != "frozen_before_first_training" or
            index.get("purpose") != "runtime" or index.get("runtime_only") is not True):
        raise ValueError("T20 release evidence does not meet required upstream states")
    return {**release, "release_sha256": _sha(path),
            "runtime_targets": cpu["target_gate"]["targets"],
            "runtime_server": cpu["config"]["server"],
            "runtime_server_sha256": cpu["server_sha256"],
            "runtime_startup_timeout": cpu["config"]["startup_timeout_seconds"],
            "index_dir": str(verified["t13_index_manifest"].parent),
            "model_path": str(verified["model_gguf"]),
            "tokenizer_dir": str(verified["tokenizer_config"].parent),
            "environment_lock": str(verified["environment_lock"]),
            "catalog": str(verified["catalog"]),
            "routing_config": str(verified["t14_routing_config"])}


def _validate_runtime_limits(settings, routing_config, targets: dict) -> None:
    if (not 0 < settings.local_timeout_seconds * 1000 <= targets["timeout_ms"] or
            not 1 <= settings.local_max_concurrency <= targets["concurrency"] or
            settings.local_max_output_tokens != targets["output_tokens"] or
            routing_config.max_prompt_tokens > targets["input_tokens"] or
            routing_config.max_prompt_tokens + settings.local_max_output_tokens >
            targets["context_tokens"]):
        raise ValueError("T20 runtime limits differ from the frozen T18 profile")


async def build_local_provider(settings) -> LocalRecipeProvider:
    """Construct only after all release files and runtime index pass local verification."""
    from recipe_distillation.rag_index import load_index
    from recipe_distillation.rag_routing import RoutingConfig
    from recipe_distillation.split_pack import alias_map, load_pinned_tokenizer

    if settings.local_release_manifest is None:
        raise ValueError("local provider needs an approved T20 release manifest")
    release = load_release(settings.local_release_manifest)
    documents, index_config, manifest = load_index(Path(release["index_dir"]))
    if manifest.get("runtime_only") is not True:
        raise ValueError("local provider requires reviewed runtime index")
    aliases, catalog_sha = alias_map(Path(release["catalog"]))
    if catalog_sha != manifest.get("catalog_sha256"):
        raise ValueError("local catalog and reviewed index differ")
    tokenizer, _ = load_pinned_tokenizer(Path(release["tokenizer_dir"]),
                                         Path(release["environment_lock"]))
    routing_config = RoutingConfig.model_validate(json.loads(Path(
        release["routing_config"]).read_text(encoding="utf-8")))
    if not routing_config.offline or routing_config.search_enabled:
        raise ValueError("T20 local routing must remain offline")
    _validate_runtime_limits(settings, routing_config, release["runtime_targets"])
    provider = LocalRecipeProvider(endpoint=settings.local_base_url, release=release,
                               tokenizer=tokenizer, documents=documents, aliases=aliases,
                               index_config=index_config, routing_config=routing_config,
                               timeout_seconds=settings.local_timeout_seconds,
                               max_output_tokens=settings.local_max_output_tokens,
                               max_concurrency=settings.local_max_concurrency)
    try:
        await provider.start()
    except BaseException:
        await provider.close()
        raise
    return provider


class LocalRecipeProvider:
    """Route reviewed KB context, generate non-thinking JSON, then validate T01/T07/T09."""

    def __init__(self, *, endpoint: str, release: dict, tokenizer, documents: list[dict],
                 aliases: dict[str, str], index_config, routing_config, timeout_seconds: float = 30,
                 max_output_tokens: int = 2048, max_concurrency: int = 1,
                 transport: httpx.AsyncBaseTransport | None = None):
        if (type(timeout_seconds) not in (int, float) or not 1 <= timeout_seconds <= 120 or
                type(max_output_tokens) is not int or not 1 <= max_output_tokens <= 4096 or
                type(max_concurrency) is not int or not 1 <= max_concurrency <= 4):
            raise ValueError("invalid local inference resource limits")
        self.endpoint = _loopback_url(endpoint)
        self.release, self.tokenizer = release, tokenizer
        self.documents, self.aliases = documents, aliases
        self.index_config, self.routing_config = index_config, routing_config
        self.timeout_seconds, self.max_output_tokens = timeout_seconds, max_output_tokens
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.process: asyncio.subprocess.Process | None = None
        self.http = httpx.AsyncClient(base_url=self.endpoint, trust_env=False,
                                      follow_redirects=False, transport=transport,
                                      timeout=httpx.Timeout(timeout_seconds))

    async def start(self) -> None:
        server = Path(self.release["runtime_server"]).resolve()
        model = Path(self.release["model_path"]).resolve()
        if (_sha(server) != self.release["runtime_server_sha256"] or
                _sha(model) != self.release["evidence"]["model_gguf"]["sha256"]):
            raise ValueError("T20 serving binary or model changed before startup")
        address = urlsplit(self.endpoint)
        targets = self.release["runtime_targets"]
        key = secrets.token_urlsafe(32)
        env = {name: value for name, value in os.environ.items()
               if not name.startswith("LLAMA_")}
        env.update(LLAMA_API_KEY=key, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        self.process = await asyncio.create_subprocess_exec(
            str(server), "--model", str(model), "--host", address.hostname,
            "--port", str(address.port), "--ctx-size", str(targets["context_tokens"]),
            "--threads", str(targets["threads"]), "--parallel", str(targets["concurrency"]),
            "-ngl", "0", "--no-webui", "--no-warmup", "--reasoning", "off",
            "--reasoning-format", "none", env=env, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        self.http.headers["Authorization"] = f"Bearer {key}"
        deadline = asyncio.get_running_loop().time() + self.release["runtime_startup_timeout"]
        while asyncio.get_running_loop().time() < deadline:
            if self.process.returncode is not None:
                break
            try:
                health = await self.http.get("/health", timeout=1)
                if health.status_code == 200:
                    async with httpx.AsyncClient(base_url=self.endpoint, trust_env=False) as guard:
                        unauthorized = await guard.post("/tokenize", json={"content": "启动"}, timeout=1)
                    if unauthorized.status_code == 401:
                        probe = await self.http.post("/tokenize", json={"content": "启动"}, timeout=1)
                        if probe.status_code == 200 and self.process.returncode is None:
                            return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
        raise RuntimeError("T20 owned llama-server did not start on its configured port")

    async def close(self) -> None:
        try:
            await self.http.aclose()
        finally:
            process = self.process
            if process is not None and process.returncode is None:
                try:
                    process.terminate()
                    await asyncio.wait_for(process.wait(), timeout=5)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
                except ProcessLookupError:
                    await process.wait()

    async def complete(self, request: dict) -> dict:
        from recipe_distillation.contract import TaskRequest, TaskResult
        from recipe_distillation.output_contract import (
            DirectOutput,
            LayeredOutput,
            convert_direct,
            convert_layered,
        )
        from recipe_distillation.rag_routing import route_request
        from recipe_distillation.semantic_validation import validate_candidate
        from recipe_distillation.training_protocol import validate_answer

        if self.process is not None and self.process.returncode is not None:
            raise LocalInferenceError("inference_failed", "本地推理进程已退出。")
        parsed = TaskRequest.model_validate(request)
        routed = route_request(parsed.model_dump(mode="json"), self.release["route"],
                               self.documents, self.aliases, self.index_config,
                               self.routing_config, self.tokenizer)
        if routed["terminal_result"] is not None:
            return {"result": routed["terminal_result"], "recipe": None,
                    "used_sources": routed["used_sources"], "usage": None,
                    "routing_state": routed["state"]}
        try:
            prompt = self.tokenizer.apply_chat_template(
                routed["messages"], tokenize=False, add_generation_prompt=True,
                enable_thinking=False)
        except (TypeError, ValueError) as error:
            raise LocalInferenceError("inference_failed", "本地模型模板不可用，请稍后重试。") from error
        if not isinstance(prompt, str) or not prompt:
            raise LocalInferenceError("inference_failed", "本地模型模板无效。")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.timeout_seconds
        try:
            await asyncio.wait_for(self.semaphore.acquire(), timeout=self.timeout_seconds)
        except asyncio.TimeoutError as error:
            raise LocalInferenceError("timeout", "本地解析队列等待超时。") from error
        try:
            try:
                response = await asyncio.wait_for(self.http.post("/completion", json={
                    "prompt": prompt, "n_predict": self.max_output_tokens,
                    "temperature": 0, "stream": False, "cache_prompt": False,
                }), timeout=max(0.0, deadline - loop.time()))
            except (asyncio.TimeoutError, httpx.TimeoutException) as error:
                raise LocalInferenceError("timeout", "本地解析超时，请稍后重试。") from error
            except httpx.HTTPError as error:
                raise LocalInferenceError("inference_failed", "本地推理服务不可用。") from error
        finally:
            self.semaphore.release()
        if (response.status_code != 200 or
                (self.process is not None and self.process.returncode is not None)):
            raise LocalInferenceError("inference_failed", "本地推理服务不可用。")
        try:
            body = _strict_completion_json(response.content)
            if (not isinstance(body, dict) or body.get("prompt") != prompt or
                    body.get("stop") is not True or not isinstance(body.get("content"), str)):
                raise ValueError("completion response shape or prompt mismatch")
            answer = _strict_completion_json(body["content"])
            if not isinstance(answer, dict):
                raise ValueError("answer is not a JSON object")
            kind = validate_answer(routed["source_text"], self.release["route"], answer)
            if kind == "non_success":
                result = TaskResult.model_validate(answer).model_dump(mode="json")
                return {"result": result, "recipe": None, "used_sources": routed["used_sources"],
                        "usage": None, "routing_state": routed["state"]}
            recipe = (convert_direct(routed["source_text"], DirectOutput.model_validate(answer))
                      if self.release["route"] == "direct" else
                      convert_layered(routed["source_text"], LayeredOutput.model_validate(answer)))
            envelope = {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
                        "training_eligible": False, "route": self.release["route"],
                        "raw_hash": hashlib.sha256(routed["source_text"].encode()).hexdigest(),
                        "output": answer, "converted_recipe": recipe.model_dump(mode="json")}
            validation = validate_candidate(routed["source_text"], envelope)
            if validation["status"] != "semantic_pass" or validation["feasibility"] != "feasible":
                raise LocalInferenceError("validation_failed", "菜谱需人工确认后再使用。",
                                          status="needs_human_review")
            return {"result": TaskResult.model_validate({"status": "success",
                    "recipe": recipe.model_dump(mode="json")}).model_dump(mode="json"),
                    "recipe": Recipe.model_validate(recipe.model_dump(mode="json")),
                    "used_sources": routed["used_sources"],
                    "usage": {"prompt_tokens": body.get("tokens_evaluated"),
                              "completion_tokens": body.get("tokens_predicted")},
                    "routing_state": routed["state"]}
        except LocalInferenceError:
            raise
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            raise LocalInferenceError("validation_failed", "本地模型输出未通过校验，请人工确认。",
                                      status="needs_human_review") from error
