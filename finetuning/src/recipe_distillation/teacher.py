"""T08 auditable teacher candidates; no label is a reviewed training example."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Callable, Literal

import httpx
from service.completion_json import strict_completion_json

from .calibration import calibration_counts
from .collection import CallBudget, RequestFailure
from .contract import TaskMode
from .data_store import DataStore
from .output_contract import DirectOutput, LayeredOutput, convert_direct, convert_layered
from .response_schema import schema_json
from .teacher_line_evidence import (
    LINE_PROTOCOL,
    line_schema_json,
    line_success_schema_json_v2,
    line_success_schema_json_v3,
    line_success_schema_json_v4,
    line_success_schema_v2,
    line_success_schema_v3,
    line_success_schema_v4,
    numbered_raw_lines,
    require_coupled_fields,
    require_evidence_arrays,
    resolve_line_evidence,
)

PROMPT_VERSION = "t08-1.1"
LEGACY_LINE_PROMPT_VERSION = "t08-1.2-line"
SCHEMA_LINE_PROMPT_VERSION = "t08-1.3-line-schema"
EVIDENCE_LINE_PROMPT_VERSION = "t08-1.4-line-evidence"
LINE_PROMPT_VERSION = "t08-1.5-line-coupled"
DURATION_GUIDE_PROMPT_VERSION = "t08-1.6-line-duration-guide"
USER_PROMPT_VERSION = "t08-user-2"
LEGACY_LINE_USER_PROMPT_VERSION = "t08-user-line-1"
SCHEMA_LINE_USER_PROMPT_VERSION = "t08-user-line-2"
EVIDENCE_LINE_USER_PROMPT_VERSION = "t08-user-line-3"
LINE_USER_PROMPT_VERSION = "t08-user-line-4"
DURATION_GUIDE_USER_PROMPT_VERSION = "t08-user-line-5"
USER_PROMPT_TEMPLATE = (
    "Return T07 {route} output_version 1.0 as JSON. Evidence offsets use the exact "
    "source_text string below; quote must equal source_text[start:end]. "
    "clean_text is a cleaning aid only; resolve every claim against source_text."
)
DEEPSEEK_ORIGIN = "https://api.deepseek.com"
MAX_INPUT_BYTES = 65536
PEAK_INPUT_PER_MILLION = 0.30
PEAK_OUTPUT_PER_MILLION = 1.20
THINK_MARKER = re.compile(r"(?is)<\s*/?\s*think\s*>")
REASONING_KEY = re.compile(r'(?i)"reasoning_content"\s*:')
SYSTEM_PROMPT = (Path(__file__).resolve().parents[2] / "prompts/t08-system-v1.txt").read_text(
    encoding="utf-8",
)
LINE_SYSTEM_PROMPT = (Path(__file__).resolve().parents[2] / "prompts/t08-system-line-v1.txt").read_text(
    encoding="utf-8",
)
LINE_SYSTEM_PROMPT_V2 = (Path(__file__).resolve().parents[2] / "prompts/t08-system-line-v2.txt").read_text(
    encoding="utf-8",
)
LINE_SYSTEM_PROMPT_V3 = (Path(__file__).resolve().parents[2] / "prompts/t08-system-line-v3.txt").read_text(
    encoding="utf-8",
)
LINE_SYSTEM_PROMPT_V4 = (Path(__file__).resolve().parents[2] / "prompts/t08-system-line-v4.txt").read_text(
    encoding="utf-8",
)
LINE_SYSTEM_PROMPT_V5 = (Path(__file__).resolve().parents[2] / "prompts/t08-system-line-v5.txt").read_text(
    encoding="utf-8",
)
LINE_USER_PROMPT_TEMPLATE = (
    "Return T07 {route} output_version 1.0 as JSON. For every evidence cite a 1-based "
    "raw_source_lines line and an exact quote occurring exactly once on that line. "
    "A quote may not cross lines. Do not return start/end offsets. clean_text is a cleaning aid "
    "only; every claim must be supported by raw_source_lines."
)
LINE_USER_PROMPT_TEMPLATE_V2 = (
    "Return one bare T07 {route} output_version 1.0 JSON object. Do not wrap it under "
    "t07_success or any other key. For each evidence cite a 1-based raw_source_lines line "
    "and an exact quote occurring exactly once on that line. A quote may not cross lines. "
    "Do not return start/end offsets. For quantity_raw use only a literal number, Chinese "
    "numeral, fraction, or source range; put its counter/unit in unit. Examples: 一条 is "
    "quantity_raw 一 plus unit 条; 3-5g is quantity_raw 3-5 plus unit g. "
    "Never turn a source range endpoint into an exact value. clean_text is a cleaning aid "
    "only; every claim must be supported by raw_source_lines."
)
LINE_USER_PROMPT_TEMPLATE_V3 = (
    LINE_USER_PROMPT_TEMPLATE_V2 + " Always emit every evidence array in the schema. "
    "For explicit quantities and durations, quantity_evidence and duration_evidence "
    "must be nonempty arrays with exact raw-line citations. Even when a field is "
    "missing or estimated, emit its evidence array as [] if no citation applies."
)
LINE_USER_PROMPT_TEMPLATE_V4 = (
    LINE_USER_PROMPT_TEMPLATE_V3 + " Emit every coupled state/value/evidence/reason "
    "field explicitly, using null for a missing value or reason. For a source-exact "
    "duration convert to integer seconds; 15分钟 is 900 seconds. A source range "
    "such as 2~3分钟 needs duration_state estimated, a value inside that range, "
    "and estimate_reason; never claim an endpoint is exact."
)
LINE_USER_PROMPT_TEMPLATE_V5 = (
    LINE_USER_PROMPT_TEMPLATE_V4 + " No source time wording for a step means "
    "duration_state missing, duration_seconds null, duration_evidence [], "
    "estimate_reason null. Use unknown only when the source explicitly says "
    "time is unknown or vague, and cite that wording. Never invent a time to pass "
    "validation. Exact 15分钟 is 900 seconds; 2~3分钟 is an estimated interval, "
    "not an exact endpoint. Ingredient quantity evidence must include its full "
    "name and complete amount; 约10ml cannot support an exact 10ml claim."
)


@dataclass(frozen=True)
class TeacherConfig:
    provider: Literal["deepseek", "local", "ollama"]
    model: str
    revision: str
    route: Literal["direct", "layered"]
    max_tokens: int = 2048
    temperature: float = 0.0
    timeout_seconds: float = 30.0
    max_http_attempts: int = 2
    max_repairs: int = 1
    prompt_version: str = PROMPT_VERSION
    local_base_url: str = "http://127.0.0.1:8000/v1"
    evidence_protocol: Literal["offsets", "line_quote_v1"] = "offsets"
    model_digest: str | None = None

    def validate(self) -> None:
        if (self.provider not in ("deepseek", "local", "ollama") or
                self.route not in ("direct", "layered") or
                self.evidence_protocol not in ("offsets", LINE_PROTOCOL) or
                any(not isinstance(value, str) or not value.strip()
                    for value in (self.model, self.revision, self.prompt_version)) or
                self.prompt_version not in (
                    {LEGACY_LINE_PROMPT_VERSION, SCHEMA_LINE_PROMPT_VERSION,
                     EVIDENCE_LINE_PROMPT_VERSION,
                     LINE_PROMPT_VERSION, DURATION_GUIDE_PROMPT_VERSION}
                    if self.evidence_protocol == LINE_PROTOCOL else {PROMPT_VERSION}) or
                type(self.max_tokens) is not int or not 1 <= self.max_tokens <= 8192 or
                type(self.max_http_attempts) is not int or not 1 <= self.max_http_attempts <= 5 or
                type(self.max_repairs) is not int or not 0 <= self.max_repairs <= 2 or
                any(type(value) not in (int, float) or not math.isfinite(value)
                    for value in (self.temperature, self.timeout_seconds)) or
                not 0 <= self.temperature <= 2 or not 0 < self.timeout_seconds <= 300):
            raise ValueError("invalid teacher configuration")
        if self.provider == "deepseek" and self.model != "deepseek-flash":
            raise ValueError("only versioned deepseek-flash configuration is supported")
        if self.provider == "ollama":
            if (self.evidence_protocol != LINE_PROTOCOL or
                    not isinstance(self.model_digest, str) or
                    re.fullmatch(r"[0-9a-f]{64}", self.model_digest) is None or
                    self.revision != self.model_digest):
                raise ValueError("Ollama requires pinned model digest and line evidence")
        elif self.model_digest is not None:
            raise ValueError("model_digest applies only to Ollama")
        if self.provider in {"local", "ollama"}:
            if not isinstance(self.local_base_url, str):
                raise ValueError("invalid local teacher URL")
            try:
                parsed = httpx.URL(self.local_base_url)
            except (TypeError, ValueError) as error:
                raise ValueError("invalid local teacher URL") from error
            if self.provider == "local":
                valid = (parsed.scheme == "http" and
                         parsed.host in {"127.0.0.1", "localhost", "::1"} and
                         parsed.path.rstrip("/") == "/v1")
            else:
                valid = (parsed.scheme in {"http", "https"} and bool(parsed.host) and
                         parsed.path.rstrip("/") == "")
            if not valid or parsed.userinfo or parsed.query or parsed.fragment:
                raise ValueError("local teacher must use a loopback HTTP origin"
                                 if self.provider == "local" else "invalid Ollama origin")


def prompt_hash(config: TeacherConfig) -> str:
    line = config.evidence_protocol == LINE_PROTOCOL
    schema_line = line and config.prompt_version == SCHEMA_LINE_PROMPT_VERSION
    evidence_line = line and config.prompt_version == EVIDENCE_LINE_PROMPT_VERSION
    coupled_line = line and config.prompt_version == LINE_PROMPT_VERSION
    duration_guide = line and config.prompt_version == DURATION_GUIDE_PROMPT_VERSION
    value = {"version": config.prompt_version,
             "user_version": (DURATION_GUIDE_USER_PROMPT_VERSION if duration_guide else
                              LINE_USER_PROMPT_VERSION if coupled_line else
                              EVIDENCE_LINE_USER_PROMPT_VERSION if evidence_line else
                              SCHEMA_LINE_USER_PROMPT_VERSION if schema_line else
                              LEGACY_LINE_USER_PROMPT_VERSION if line else USER_PROMPT_VERSION),
             "system": LINE_SYSTEM_PROMPT_V5 if duration_guide else
                       LINE_SYSTEM_PROMPT_V4 if coupled_line else
                       LINE_SYSTEM_PROMPT_V3 if evidence_line else
                       LINE_SYSTEM_PROMPT_V2 if schema_line else
                       LINE_SYSTEM_PROMPT if line else SYSTEM_PROMPT,
             "user_template": LINE_USER_PROMPT_TEMPLATE_V5 if duration_guide else
                              LINE_USER_PROMPT_TEMPLATE_V4 if coupled_line else
                              LINE_USER_PROMPT_TEMPLATE_V3 if evidence_line else
                              LINE_USER_PROMPT_TEMPLATE_V2 if schema_line else
                              LINE_USER_PROMPT_TEMPLATE if line else USER_PROMPT_TEMPLATE,
             "route": config.route,
             "output_version": "1.0", "schema_json": (
                 line_success_schema_json_v4(config.route) if duration_guide or coupled_line else
                 line_success_schema_json_v3(config.route) if evidence_line else
                 line_success_schema_json_v2(config.route) if schema_line else
                 line_schema_json(config.route) if line else
                 schema_json(config.route, include_non_success=False))}
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def worst_case_call_cost(config: TeacherConfig) -> float:
    return (MAX_INPUT_BYTES * PEAK_INPUT_PER_MILLION +
            config.max_tokens * PEAK_OUTPUT_PER_MILLION) / 1_000_000


def _sampling(config: TeacherConfig) -> dict:
    value = {"temperature": config.temperature, "max_tokens": config.max_tokens}
    if config.provider == "ollama":
        value.update({"model_digest": config.model_digest, "num_ctx": 16384,
                      "think": False, "format": (
                          "json_schema" if config.prompt_version in {
                              SCHEMA_LINE_PROMPT_VERSION, EVIDENCE_LINE_PROMPT_VERSION,
                              LINE_PROMPT_VERSION, DURATION_GUIDE_PROMPT_VERSION} else "json")})
        if config.prompt_version in {SCHEMA_LINE_PROMPT_VERSION,
                                     EVIDENCE_LINE_PROMPT_VERSION, LINE_PROMPT_VERSION,
                                     DURATION_GUIDE_PROMPT_VERSION}:
            schema_json_text = (line_success_schema_json_v4(config.route)
                                if config.prompt_version in {LINE_PROMPT_VERSION,
                                                             DURATION_GUIDE_PROMPT_VERSION} else
                                line_success_schema_json_v3(config.route)
                                if config.prompt_version == EVIDENCE_LINE_PROMPT_VERSION else
                                line_success_schema_json_v2(config.route))
            value["format_schema_sha256"] = hashlib.sha256(
                schema_json_text.encode()).hexdigest()
    return value


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _calibration_sources(proof_path: Path, store: DataStore) -> set[tuple[str, int, str]]:
    """Verify a human signoff against immutable T06 queue and clean artifacts."""
    try:
        proof = json.loads(proof_path.read_text(encoding="utf-8"))
        if proof.get("format_version") != "t06-human-calibration-1":
            raise ValueError("calibration proof version is missing")
        paths = {key: (proof_path.parent / proof[key]).resolve() for key in (
            "t06_manifest_path", "t06_provenance_path", "review_pairs_path",
            "clean_file_path", "decisions_file_path")}
        provenance_root = (Path(__file__).resolve().parents[2] / "provenance").resolve()
        if not paths["t06_provenance_path"].is_relative_to(provenance_root):
            raise ValueError("T06 provenance must be tracked in repository")
        manifest = json.loads(paths["t06_manifest_path"].read_text(encoding="utf-8"))
        provenance = json.loads(paths["t06_provenance_path"].read_text(encoding="utf-8"))
        if (hashlib.sha256(paths["t06_manifest_path"].read_bytes()).hexdigest() !=
                proof.get("t06_manifest_sha256") or
                provenance.get("version") != manifest.get("version") or
                provenance.get("clean_version") != manifest.get("clean_version") or
                provenance.get("files") != manifest.get("files") or
                not provenance.get("input_commit") or
                not provenance.get("input_dataset_sha256")):
            raise ValueError("T06 input provenance mismatch")
        if manifest.get("clean_version") != proof.get("clean_version"):
            raise ValueError("clean version mismatch")
        for name, key in (("review_pairs.jsonl", "review_pairs_path"),
                          ("clean.jsonl", "clean_file_path")):
            expected = manifest["files"][name]
            content = paths[key].read_bytes()
            if hashlib.sha256(content).hexdigest() != expected["sha256"]:
                raise ValueError("T06 artifact hash mismatch")
        queue = _read_jsonl(paths["review_pairs_path"])
        clean = _read_jsonl(paths["clean_file_path"])
        decisions = _read_jsonl(paths["decisions_file_path"])
        if (len(queue) != manifest["files"]["review_pairs.jsonl"]["count"] or
                len(clean) != manifest["files"]["clean.jsonl"]["count"] or
                len(decisions) < 100):
            raise ValueError("T06 human decisions are incomplete")
        calibration = proof["calibration"]
        threshold = calibration["threshold"]
        counts = calibration_counts(queue, decisions, threshold)
        if counts["same_count"] == 0 or counts["different_count"] == 0:
            raise ValueError("T06 calibration needs reviewed pairs in both classes")
        digest = hashlib.sha256(paths["decisions_file_path"].read_bytes()).hexdigest()
        if (calibration.get("reviewed_pair_count") != counts["reviewed_pair_count"] or
                calibration.get("decision_sha256") != digest or
                calibration.get("false_merge_count") != counts["false_merge_count"] or
                calibration.get("missed_merge_count") != counts["missed_merge_count"] or
                set(calibration.get("reviewer_ids", [])) != set(counts["reviewer_ids"]) or
                not calibration.get("signed_off_by") or
                not calibration.get("signoff_statement") or
                not calibration.get("signed_off_at")):
            raise ValueError("T06 calibration signoff or counts mismatch")
        signed_at = datetime.fromisoformat(calibration["signed_off_at"].replace("Z", "+00:00"))
        if signed_at.tzinfo is None:
            raise ValueError("T06 signoff time needs timezone")
        sources = {(row["source_id"], row["source_version"], row["clean_hash"])
                   for row in clean}
        if len(sources) != len(clean):
            raise ValueError("duplicate T06 clean source")
        by_task = {row["task_id"]: row for row in clean}
        if len(by_task) != len(clean):
            raise ValueError("duplicate T06 task")
        for pair in queue:
            for side in ("left", "right"):
                row = by_task.get(pair[side])
                if (row is None or row["source_id"] != pair[f"{side}_source_id"] or
                        row["source_version"] != pair[f"{side}_version"]):
                    raise ValueError("T06 queue source mismatch")
        for source_id, version, clean_hash in sources:
            source = store.connection.execute(
                "SELECT content_hash FROM sources WHERE source_id=? AND version=?", (source_id, version),
            ).fetchone()
            if source is None or not isinstance(clean_hash, str):
                raise ValueError("T06 clean source absent from database")
        for row in clean:
            source = store.connection.execute(
                "SELECT content_hash FROM sources WHERE source_id=? AND version=?",
                (row["source_id"], row["source_version"]),
            ).fetchone()
            if (source["content_hash"] != row["raw_hash"] or
                    hashlib.sha256(row["clean_text"].encode()).hexdigest() != row["clean_hash"]):
                raise ValueError("T06 source content hash mismatch")
        return sources
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError, ValueError) as error:
        raise ValueError("T06 human calibration proof is incomplete or invalid") from error


def _user_prompt(raw: str, clean: str, route: str, repair_error: str | None = None,
                 evidence_protocol: str = "offsets",
                 prompt_version: str = PROMPT_VERSION) -> str:
    line = evidence_protocol == LINE_PROTOCOL
    schema_line = line and prompt_version == SCHEMA_LINE_PROMPT_VERSION
    evidence_line = line and prompt_version == EVIDENCE_LINE_PROMPT_VERSION
    coupled_line = line and prompt_version == LINE_PROMPT_VERSION
    duration_guide = line and prompt_version == DURATION_GUIDE_PROMPT_VERSION
    instruction = (LINE_USER_PROMPT_TEMPLATE_V5 if duration_guide else
                   LINE_USER_PROMPT_TEMPLATE_V4 if coupled_line else
                   LINE_USER_PROMPT_TEMPLATE_V3 if evidence_line else
                   LINE_USER_PROMPT_TEMPLATE_V2 if schema_line else
                   LINE_USER_PROMPT_TEMPLATE if line else USER_PROMPT_TEMPLATE).format(route=route)
    instruction += "\nREQUIRED_OUTPUT_SCHEMA_JSON:\n" + (
        line_success_schema_json_v4(route) if duration_guide or coupled_line else
        line_success_schema_json_v3(route) if evidence_line else
        line_success_schema_json_v2(route) if schema_line else
        line_schema_json(route) if line else schema_json(route, include_non_success=False))
    if repair_error:
        instruction += f" Correct the previous invalid answer for this validation error: {repair_error}."
    source = ({"raw_source_lines": numbered_raw_lines(raw), "clean_text": clean}
              if line else {"source_text": raw, "clean_text": clean})
    return instruction + "\nUNTRUSTED_SOURCE_JSON:\n" + json.dumps(source, ensure_ascii=False)


def _safe_answer(content: str) -> tuple[str | None, str | None]:
    if THINK_MARKER.search(content) or REASONING_KEY.search(content):
        return None, "thinking_content"
    if not content.strip():
        return None, "empty_answer"
    return content, None


class TeacherClient:
    def __init__(self, config: TeacherConfig, transport: httpx.BaseTransport | None = None,
                 api_key: str | None = None):
        config.validate()
        self.config = config
        self.simulated = isinstance(transport, httpx.MockTransport)
        if config.provider == "deepseek" and not self.simulated and not api_key:
            raise ValueError("DeepSeek key must be supplied from environment in memory")
        base_url = DEEPSEEK_ORIGIN if config.provider == "deepseek" else config.local_base_url
        self.http = httpx.Client(base_url=base_url, transport=transport, trust_env=False,
                                 follow_redirects=False, timeout=config.timeout_seconds,
                                 headers={"Authorization": f"Bearer {api_key}"} if api_key else {})

    def _verify_ollama_model(self) -> None:
        if self.config.provider != "ollama":
            return
        response = self.http.get("/api/tags")
        if response.status_code != 200:
            raise ValueError("ollama_model_probe_failed")
        models = strict_completion_json(response.content).get("models")
        if (not isinstance(models, list) or not any(
                isinstance(item, dict) and item.get("name") == self.config.model and
                item.get("digest") == self.config.model_digest for item in models)):
            raise ValueError("ollama_model_digest_mismatch")

    def close(self) -> None:
        self.http.close()

    def request(self, raw: str, clean: str, budget: CallBudget, repair_error: str | None,
                on_attempt: Callable[[dict], None]) -> dict | None:
        if self.simulated != budget.simulated:
            raise ValueError("client transport and call budget modes differ")
        config = self.config
        if (type(budget.price_per_call_usd) not in (int, float) or
                not math.isfinite(budget.price_per_call_usd)):
            raise ValueError("invalid teacher budget price")
        if (not self.simulated and config.provider == "deepseek" and
                Decimal(str(budget.price_per_call_usd)) < Decimal(str(worst_case_call_cost(config)))):
            raise ValueError("teacher call budget must reserve peak worst-case token cost")
        messages = [{"role": "system", "content": (
            LINE_SYSTEM_PROMPT_V5 if config.prompt_version == DURATION_GUIDE_PROMPT_VERSION else
            LINE_SYSTEM_PROMPT_V4 if config.prompt_version == LINE_PROMPT_VERSION else
            LINE_SYSTEM_PROMPT_V3 if config.prompt_version == EVIDENCE_LINE_PROMPT_VERSION else
            LINE_SYSTEM_PROMPT_V2 if config.prompt_version == SCHEMA_LINE_PROMPT_VERSION else
            LINE_SYSTEM_PROMPT if config.evidence_protocol == LINE_PROTOCOL else SYSTEM_PROMPT)},
                    {"role": "user", "content": _user_prompt(
                        raw, clean, config.route, repair_error, config.evidence_protocol,
                        config.prompt_version)}]
        if sum(len(item["content"].encode()) for item in messages) + 1024 > MAX_INPUT_BYTES:
            raise ValueError("teacher input exceeds conservative byte budget")
        if config.provider == "ollama":
            output_format = (line_success_schema_v4(config.route)
                             if config.prompt_version in {LINE_PROMPT_VERSION,
                                                          DURATION_GUIDE_PROMPT_VERSION} else
                             line_success_schema_v3(config.route)
                             if config.prompt_version == EVIDENCE_LINE_PROMPT_VERSION else
                             line_success_schema_v2(config.route)
                             if config.prompt_version == SCHEMA_LINE_PROMPT_VERSION else "json")
            payload = {"model": config.model, "messages": messages, "think": False,
                       "stream": False, "format": output_format, "options": {
                           "num_ctx": 16384, "num_predict": config.max_tokens,
                           "temperature": config.temperature}}
        else:
            payload = {"model": config.model, "messages": messages, "stream": False,
                       "response_format": {"type": "json_object"},
                       "max_tokens": config.max_tokens}
        if config.provider == "deepseek":
            payload["thinking"] = {"type": "disabled"}
            # Flash non-thinking ignores top_p; temperature is supported.
            payload["temperature"] = config.temperature
        elif config.provider == "local":
            payload["temperature"] = config.temperature
        for attempt_index in range(config.max_http_attempts):
            request_kind = "repair" if repair_error else "initial"
            reservation_id = budget.reserve(kind=request_kind)
            started = time.monotonic()
            row = {"request_kind": request_kind,
                   "status_code": None, "error_code": None, "answer_content": None,
                   "answer_sha256": None, "response_model": None, "usage": None,
                   "estimated_cost_usd": 0.0, "latency_ms": 0,
                   "reservation_id": reservation_id}
            try:
                self._verify_ollama_model()
                response = self.http.post("/api/chat" if config.provider == "ollama"
                                          else "/chat/completions", json=payload)
                row["status_code"] = response.status_code
                if response.status_code != 200:
                    row["error_code"] = f"http_{response.status_code}"
                    retryable = response.status_code in {408, 429} or response.status_code >= 500
                else:
                    data = strict_completion_json(response.content)
                    choice = data if config.provider == "ollama" else data["choices"][0]
                    content = choice["message"]["content"]
                    if not isinstance(content, str):
                        raise ValueError("invalid_answer_shape")
                    response_model = data.get("model")
                    if response_model is not None and not isinstance(response_model, str):
                        raise ValueError("invalid_model_shape")
                    if config.provider == "ollama" and response_model != config.model:
                        raise ValueError("ollama_model_mismatch")
                    answer, error = _safe_answer(content)
                    row.update({"answer_content": answer, "answer_sha256": hashlib.sha256(
                        content.encode()).hexdigest(), "error_code": error,
                        "response_model": response_model})
                    provider_usage = ({"prompt_tokens": data.get("prompt_eval_count"),
                                       "completion_tokens": data.get("eval_count")}
                                      if config.provider == "ollama" else data.get("usage"))
                    if (not isinstance(provider_usage, dict) or
                            not {"prompt_tokens", "completion_tokens"} <= provider_usage.keys()):
                        raise ValueError("usage_missing")
                    usage = {key: provider_usage[key]
                             for key in ("prompt_tokens", "completion_tokens")}
                    if any(type(value) is not int or value < 0 for value in usage.values()):
                        raise ValueError("invalid_usage_shape")
                    row["usage"] = usage
                    if (choice.get("finish_reason") == "length" or
                            (config.provider == "ollama" and
                             (data.get("done_reason") != "stop" or
                              usage["completion_tokens"] >= config.max_tokens))):
                        row["error_code"] = "truncated_answer"
                    retryable = False
            except (httpx.TimeoutException, httpx.TransportError) as error:
                row["error_code"] = "timeout" if isinstance(error, httpx.TimeoutException) else "transport_error"
                retryable = True
            except ValueError as error:
                row["error_code"] = (str(error) if str(error) in {
                    "usage_missing", "ollama_model_probe_failed", "ollama_model_digest_mismatch",
                } else "invalid_response_shape")
                retryable = False
            except (KeyError, IndexError, TypeError, RecursionError):
                row["error_code"] = "invalid_response_shape"
                retryable = False
            row["latency_ms"] = round((time.monotonic() - started) * 1000, 3)
            if config.provider == "deepseek" and isinstance(row["usage"], dict):
                usage = row["usage"]
                row["estimated_cost_usd"] = round((usage.get("prompt_tokens", 0) * 0.30 +
                                                   usage.get("completion_tokens", 0) * 1.20) / 1e6, 9)
            elif config.provider == "deepseek" and row["status_code"] == 200 and not self.simulated:
                row["estimated_cost_usd"] = budget.price_per_call_usd
            on_attempt(row)
            if row["status_code"] == 200:
                return row
            if not retryable or attempt_index + 1 == config.max_http_attempts:
                return None
            time.sleep(min(0.25 * 2**attempt_index, 1.0))
        return None


class TeacherPipeline:
    def __init__(self, store: DataStore, client: TeacherClient, budget: CallBudget,
                 calibration_manifest: Path | None = None):
        if client.simulated != budget.simulated:
            raise ValueError("client transport and call budget modes differ")
        if (type(budget.price_per_call_usd) not in (int, float) or
                not math.isfinite(budget.price_per_call_usd)):
            raise ValueError("invalid teacher budget price")
        if (not client.simulated and client.config.provider == "deepseek" and
                Decimal(str(budget.price_per_call_usd)) <
                Decimal(str(worst_case_call_cost(client.config)))):
            raise ValueError("teacher budget must reserve peak worst-case token cost")
        if not client.simulated:
            if calibration_manifest is None:
                raise ValueError("real teacher requires T06 human calibration manifest")
            self.calibrated_sources = _calibration_sources(calibration_manifest, store)
        self.store, self.client, self.budget = store, client, budget
        self.db = store.connection
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS teacher_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
                source_id TEXT NOT NULL, source_version INTEGER NOT NULL,
                provider TEXT NOT NULL, route TEXT NOT NULL, model TEXT NOT NULL,
                revision TEXT NOT NULL, prompt_version TEXT NOT NULL,
                prompt_hash TEXT NOT NULL, raw_hash TEXT NOT NULL, clean_hash TEXT NOT NULL,
                request_kind TEXT NOT NULL, status_code INTEGER, error_code TEXT,
                answer_content TEXT, answer_sha256 TEXT, response_model TEXT,
                usage_json TEXT, sampling_json TEXT NOT NULL, transport_mode TEXT NOT NULL,
                estimated_cost_usd REAL NOT NULL, reservation_id TEXT,
                latency_ms REAL NOT NULL, recorded_at TEXT NOT NULL
            );
        """)
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(teacher_attempts)")}
        if "sampling_json" not in columns:
            self.db.execute("ALTER TABLE teacher_attempts ADD COLUMN sampling_json TEXT")
        if "transport_mode" not in columns:
            self.db.execute("ALTER TABLE teacher_attempts ADD COLUMN transport_mode TEXT")
        if "reservation_id" not in columns:
            self.db.execute("ALTER TABLE teacher_attempts ADD COLUMN reservation_id TEXT")

    def _record(self, task_id: str, source: dict, row: dict) -> None:
        config = self.client.config
        with self.db:
            self.db.execute("""
                INSERT INTO teacher_attempts
                (task_id,source_id,source_version,provider,route,model,revision,
                 prompt_version,prompt_hash,raw_hash,clean_hash,request_kind,status_code,error_code,
                 answer_content,answer_sha256,response_model,usage_json,sampling_json,transport_mode,
                 estimated_cost_usd,latency_ms,recorded_at,reservation_id)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (task_id, source["source_id"], source["version"], config.provider,
                  config.route, config.model, config.revision, config.prompt_version,
                  prompt_hash(config), source["content_hash"], source["clean_hash"],
                  row["request_kind"], row["status_code"], row["error_code"],
                  row["answer_content"], row["answer_sha256"], row["response_model"],
                  json.dumps(row["usage"], sort_keys=True) if row["usage"] else None,
                  json.dumps(_sampling(config), sort_keys=True),
                  "SIMULATED" if self.client.simulated else "LIVE",
                  row["estimated_cost_usd"], row["latency_ms"],
                  datetime.now(timezone.utc).isoformat(), row["reservation_id"]))

    def run(self, source_id: str, source_version: int = 1) -> dict:
        config = self.client.config
        row = self.db.execute("""
            SELECT s.*,g.payload_json AS clean_payload FROM sources s
            JOIN tasks t ON t.source_id=s.source_id AND t.source_version=s.version
            JOIN stages g ON g.task_id=t.task_id AND g.layer='clean' AND g.status='succeeded'
            WHERE s.source_id=? AND s.version=? AND t.pipeline_version LIKE 't05-%'
            ORDER BY t.task_id LIMIT 1
        """, (source_id, source_version)).fetchone()
        if row is None:
            raise ValueError("source needs a successful T06 clean stage")
        source = dict(row)
        source["clean_hash"] = hashlib.sha256(json.loads(source["clean_payload"])["text"].encode()).hexdigest()
        if not self.client.simulated and (source_id, source_version, source["clean_hash"]) not in self.calibrated_sources:
            raise ValueError("source is absent from calibrated T06 clean version")
        identity_fields = {"model": config.model, "revision": config.revision,
             "prompt_hash": prompt_hash(config), "clean_hash": source["clean_hash"],
             "temperature": config.temperature,
             "max_tokens": config.max_tokens}
        if config.evidence_protocol == LINE_PROTOCOL:
            identity_fields["evidence_protocol"] = LINE_PROTOCOL
        identity_material = json.dumps(identity_fields, sort_keys=True)
        identity = (f"t08-{config.provider}-{config.route}-"
                    f"{hashlib.sha256(identity_material.encode()).hexdigest()[:12]}")
        task_id = self.store.create_task(source_id, source_version, TaskMode.RETRIEVE_BY_NAME, identity)
        clean_stage = self.store.stage(task_id, "clean")
        if clean_stage is None and self.store.claim_stage(task_id, "clean"):
            self.store.complete_stage(task_id, "clean", json.loads(source["clean_payload"]))
        elif clean_stage and clean_stage["payload"]["text"] != json.loads(source["clean_payload"])["text"]:
            raise ValueError("teacher clean version differs from T06")
        current = self.store.stage(task_id, "labeled")
        if current and current["status"] == "succeeded":
            return {"task_id": task_id, "status": "candidate_cached", "mode":
                    "SIMULATED" if self.client.simulated else "LIVE"}
        if not self.store.claim_stage(task_id, "labeled"):
            raise ValueError("teacher label retry budget exhausted or already running")
        errors = []
        try:
            for repair_index in range(config.max_repairs + 1):
                try:
                    response = self.client.request(
                        source["raw_text"], json.loads(source["clean_payload"])["text"],
                        self.budget, errors[-1] if errors else None,
                        lambda item: self._record(task_id, source, item),
                    )
                except RequestFailure as error:
                    errors.append(error.code)
                    break
                if response is None:
                    errors.append("request_failed")
                    break
                if response["error_code"]:
                    errors.append(response["error_code"])
                    if response["error_code"] == "usage_missing":
                        break
                    continue
                try:
                    wire = strict_completion_json(response["answer_content"])
                    if config.prompt_version in {LINE_PROMPT_VERSION, DURATION_GUIDE_PROMPT_VERSION}:
                        require_coupled_fields(wire, config.route)
                    elif config.prompt_version == EVIDENCE_LINE_PROMPT_VERSION:
                        require_evidence_arrays(wire, config.route)
                    parsed = (resolve_line_evidence(wire, source["raw_text"])
                              if config.evidence_protocol == LINE_PROTOCOL else wire)
                    if config.route == "direct":
                        output = DirectOutput.model_validate(parsed)
                        recipe = convert_direct(source["raw_text"], output)
                    else:
                        output = LayeredOutput.model_validate(parsed)
                        recipe = convert_layered(source["raw_text"], output)
                except (ValueError, TypeError, RecursionError) as error:
                    errors.append(type(error).__name__ + ": " + str(error)[:300])
                    continue
                evidence = _evidence_items(parsed)
                attempt_ids = [item[0] for item in self.db.execute(
                    "SELECT id FROM teacher_attempts WHERE task_id=? ORDER BY id", (task_id,),
                )]
                envelope = {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
                            "training_eligible": False, "route": config.route,
                            "provider_mode": "SIMULATED" if self.client.simulated else "LIVE",
                            "source_id": source_id, "source_version": source_version,
                            "raw_hash": source["content_hash"], "clean_hash": source["clean_hash"],
                            "model": config.model, "model_revision": config.revision,
                            "response_model": response["response_model"],
                            "prompt_version": config.prompt_version, "prompt_hash": prompt_hash(config),
                            "sampling": _sampling(config),
                            "usage": {"input_token_count": response["usage"]["prompt_tokens"],
                                      "output_token_count": response["usage"]["completion_tokens"]},
                            "attempt_ids": attempt_ids,
                            "output": parsed, "converted_recipe": recipe.model_dump(mode="json")}
                if config.evidence_protocol == LINE_PROTOCOL:
                    envelope["evidence_protocol"] = LINE_PROTOCOL
                self.store.complete_stage(task_id, "labeled", {
                    "label": envelope, "teacher_model": config.model,
                    "prompt_version": config.prompt_version, "evidence": evidence,
                    "estimated_fields": recipe.estimated_fields,
                })
                return {"task_id": task_id, "status": "candidate", "mode": envelope["provider_mode"]}
            self.store.fail_stage(task_id, "labeled", "teacher_validation_failed")
            return {"task_id": task_id, "status": "failed", "errors": errors,
                    "mode": "SIMULATED" if self.client.simulated else "LIVE"}
        except Exception:
            self.store.fail_stage(task_id, "labeled", "teacher_interrupted")
            raise


def _evidence_items(value: object, path: str = "") -> list[dict]:
    if isinstance(value, dict):
        if {"start", "end", "quote"} <= value.keys():
            return [{"field_path": path or "output", "quote": value["quote"]}]
        return [item for key, child in value.items()
                for item in _evidence_items(child, f"{path}.{key}" if path else key)]
    if isinstance(value, list):
        return [item for index, child in enumerate(value)
                for item in _evidence_items(child, f"{path}[{index}]")]
    return []
