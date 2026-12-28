"""T14 source-preserving routing and paired base/RAG evaluation."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contract import TaskRequest, TaskResult
from .evaluation import BaselineConfig, OpenAICompatibleRunner, evaluate_one, summarize
from .gold_review import FinalReview
from .metrics_provenance import rules_provenance
from .rag_index import IndexConfig, load_index, query
from .split_pack import (
    _blocked_gold,
    _gold_snapshot,
    _leakage_checks,
    _record_text,
    alias_map,
    load_pinned_tokenizer,
    normalized_name,
)
from .training_protocol import PROMPT_SHA256 as BASE_PROMPT_SHA256
from .training_protocol import messages

ROUTING_VERSION = "t14-1.0"
CONTEXT_PROMPT_VERSION = "t14-context-v1"
CONTEXT_PROMPT = (Path(__file__).resolve().parents[2] / "prompts/t14-context-v1.txt").read_text(
    encoding="utf-8",
)
CONTEXT_PROMPT_SHA256 = hashlib.sha256((BASE_PROMPT_SHA256 + "\n" + CONTEXT_PROMPT).encode()).hexdigest()


class RoutingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    routing_version: str = ROUTING_VERSION
    search_enabled: bool = False
    offline: bool = True
    max_references: int = Field(default=3, strict=True, ge=1, le=3)
    max_reference_chars: int = Field(default=1200, strict=True, ge=100, le=4000)
    max_prompt_tokens: int = Field(default=4096, strict=True, ge=256, le=16384)

    @model_validator(mode="after")
    def checked(self):
        if self.routing_version != ROUTING_VERSION:
            raise ValueError("unsupported T14 routing version")
        return self


def _source_text(document: dict) -> str:
    chunks = document["snippets"]
    if not chunks or chunks[0]["start"] != 0:
        raise ValueError("reviewed source chunks are incomplete")
    expected = 0
    parts = []
    for chunk in chunks:
        if chunk["start"] != expected or chunk["end"] <= expected or len(chunk["text"]) != (
            chunk["end"] - chunk["start"]
        ):
            raise ValueError("reviewed source chunk range mismatch")
        parts.append(chunk["text"])
        expected = chunk["end"]
    text = "".join(parts)
    if hashlib.sha256(text.encode()).hexdigest() != document["raw_hash"]:
        raise ValueError("reviewed source chunk hash mismatch")
    return text


def _source_ref(document: dict, snippet: dict | None, role: str) -> dict:
    result = {"role": role, "source_id": document["source_id"],
              "source_version": document["source_version"], "family_id": document["family_id"],
              "raw_hash": document["raw_hash"]}
    if snippet is not None:
        result.update({"start": snippet["start"], "end": snippet["end"]})
    return result


def _terminal(status: str, code: str, message: str) -> dict:
    return TaskResult.model_validate({"status": status, "error_code": code,
                                      "message": message}).model_dump(mode="json")


def _token_count(tokenizer, chat: list[dict], *, model: str = "Qwen/Qwen3-0.6B") -> int:
    from .t23_training import _ids

    kwargs = {"tokenize": True, "add_generation_prompt": True}
    if model != "Qwen/Qwen3.5-0.8B":
        kwargs["enable_thinking"] = False
    return len(_ids(tokenizer.apply_chat_template(chat, **kwargs)))


def _context_messages(request: dict, source_text: str | None, route: str,
                      references: list[dict]) -> list[dict]:
    chat = messages(request, source_text, route)
    chat[0] = {"role": "system", "content": chat[0]["content"] + "\n" + CONTEXT_PROMPT}
    user = json.loads(chat[1]["content"])
    user["retrieval_context"] = references
    chat[1] = {"role": "user", "content": json.dumps(user, ensure_ascii=False, sort_keys=True)}
    return chat


def route_request(request: dict, route: str, documents: list[dict], aliases: dict[str, str],
                  index_config: IndexConfig, config: RoutingConfig, tokenizer,
                  *, selected_source: tuple[str, int] | None = None,
                  model: str = "Qwen/Qwen3-0.6B") -> dict:
    task = TaskRequest.model_validate(request)
    base_source = task.text if task.mode.value == "extract_text" else None
    base = messages(task.model_dump(mode="json"), base_source, route)
    base_tokens = _token_count(tokenizer, base, model=model)
    started = time.monotonic()
    text = task.text if task.mode.value == "extract_text" else task.dish_name
    matches = query(documents, text, aliases, index_config)
    references = []
    used_sources = []
    source_text = base_source
    selected_reviewed_recipe = None
    terminal = None
    state = "ready"
    if task.mode.value == "retrieve_by_name":
        normalized = normalized_name(task.dish_name)
        name_key = aliases.get(normalized, normalized)
        exact_docs = [doc for doc in documents if doc["name_key"] == name_key]
        if selected_source is not None:
            exact_docs = [doc for doc in exact_docs if (doc["source_id"], doc["source_version"]) ==
                          selected_source]
            if not exact_docs:
                terminal = _terminal("needs_human_review", "ambiguous_source",
                                     "selected source is not an exact reviewed name match")
                state = "invalid_selection"
        elif len(exact_docs) > 1:
            terminal = _terminal("needs_human_review", "ambiguous_source",
                                 "multiple reviewed versions need explicit source selection")
            state = "ambiguous_versions"
        if terminal is None and not exact_docs:
            search_state = ("offline_disabled" if config.offline else
                            "not_configured" if config.search_enabled else "disabled")
            terminal = _terminal("insufficient_information", "source_not_found",
                                 "no exact reviewed source; search " + search_state)
            state = "source_not_found"
        if terminal is None:
            document = exact_docs[0]
            source_text = _source_text(document)
            selected_reviewed_recipe = document["recipe"]
            snippet = document["snippets"][0] if document["snippets"] else None
            # The complete reviewed text is already in source_text. Its identity is
            # mandatory prompt context, independent of the optional snippet budget.
            references = [_source_ref(document, snippet, "selected_recipe_source")]
            used_sources = [_source_ref(document, snippet, "selected_recipe_source")]
    else:
        for match in matches["results"][:config.max_references]:
            document = next(doc for doc in documents if doc["document_id"] == match["document_id"])
            terms = sorted({term for term in document["ingredients"] + document["equipment"]
                            if term in task.text})
            if not terms:
                continue
            reference = {**_source_ref(document, match["snippet"], "terminology_reference"),
                         "terms": terms}
            references.append(reference)
            used_sources.append(_source_ref(document, match["snippet"], "terminology_reference"))
    retrieval_ms = round((time.monotonic() - started) * 1000, 3)
    if terminal is None:
        if task.mode.value == "extract_text":
            while references and len(json.dumps(references, ensure_ascii=False)) > config.max_reference_chars:
                references.pop()
                used_sources.pop()
        chat = _context_messages(task.model_dump(mode="json"), source_text, route, references)
        prompt_tokens = _token_count(tokenizer, chat, model=model)
        if prompt_tokens > config.max_prompt_tokens:
            terminal = _terminal("needs_human_review", "validation_failed",
                                 "routing prompt exceeds fixed token budget")
            state = "prompt_over_budget"
            chat = None
    else:
        chat = None
        prompt_tokens = base_tokens
    return {"routing_version": ROUTING_VERSION, "prompt_version": CONTEXT_PROMPT_VERSION,
            "prompt_sha256": CONTEXT_PROMPT_SHA256, "state": state,
            "terminal_result": terminal, "messages": chat,
            "source_text": source_text if terminal is None else None,
            "selected_reviewed_recipe": selected_reviewed_recipe if terminal is None else None,
            "used_sources": used_sources if terminal is None else [],
            "retrieval_latency_ms": retrieval_ms, "base_prompt_tokens": base_tokens,
            "prompt_tokens": prompt_tokens, "prompt_token_delta": prompt_tokens - base_tokens,
            "candidate_count": len(matches["results"]), "exact_match_count": sum(
                item["match_type"] == "exact_name_or_alias" for item in matches["results"])}


def evaluate_base_and_rag(gold: list[dict], gold_sources: list[str | None],
                          documents: list[dict], aliases: dict[str, str],
                          index_config: IndexConfig, routing_config: RoutingConfig,
                          baseline_config: BaselineConfig, tokenizer, runner,
                          *, dataset_version: str,
                          routes: tuple[str, ...] = ("direct", "layered")) -> dict:
    if len(gold) != len(gold_sources):
        raise ValueError("Gold case and source counts differ")
    if not routes or len(set(routes)) != len(routes) or set(routes) - {"direct", "layered"}:
        raise ValueError("T14 routes must be unique direct/layered selections")
    output = {}
    for route in routes:
        base_rows, rag_rows = [], []
        for case, gold_source in zip(gold, gold_sources):
            request = TaskRequest.model_validate(case["request"])
            base_source = request.text if request.mode.value == "extract_text" else None
            base_row = evaluate_one(case, base_source, route, runner,
                                    gold_source_text=gold_source, input_policy="request_only_base")
            base_rows.append(base_row)
            model_kwargs = ({"model": baseline_config.model} if baseline_config.model ==
                            "Qwen/Qwen3.5-0.8B" else {})
            routed = route_request(case["request"], route, documents, aliases, index_config,
                                   routing_config, tokenizer, **model_kwargs)
            base_row["prompt_tokens_local"] = routed["base_prompt_tokens"]
            if routed["terminal_result"] is not None:
                rag_row = evaluate_one(case, None, route, lambda *_: {"error": "routing_unavailable"},
                                       gold_source_text=gold_source, input_policy="rag_index")
                rag_row["final_result"] = routed["terminal_result"]
                rag_row["error_class"] = "router_" + routed["state"]
            else:
                def routed_runner(_chat, requested_route, case_id):
                    return runner(routed["messages"], requested_route, case_id)

                rag_row = evaluate_one(case, routed["source_text"], route, routed_runner,
                                       gold_source_text=gold_source, input_policy="rag_index")
            rag_row["routing"] = {key: value for key, value in routed.items()
                                  if key not in {"messages", "source_text", "terminal_result",
                                                 "selected_reviewed_recipe"}}
            if routed["messages"] is not None:
                rag_row["routing"]["model_messages_sha256"] = hashlib.sha256(json.dumps(
                    routed["messages"], ensure_ascii=False, sort_keys=True,
                    separators=(",", ":")).encode()).hexdigest()
            rag_row["used_sources"] = routed["used_sources"]
            rag_row["prompt_tokens_local"] = (routed["prompt_tokens"] if routed["state"] == "ready"
                                              else None)
            rag_row["prompt_token_delta"] = (routed["prompt_token_delta"] if routed["state"] == "ready"
                                             else None)
            rag_rows.append(rag_row)
        ids = [row["request_id"] for row in base_rows]
        if ids != [row["request_id"] for row in rag_rows] or len(ids) != len(set(ids)):
            raise ValueError("base and RAG cases are not paired by source-bound identity")
        output["base_" + route] = base_rows
        output["rag_" + route] = rag_rows
    reports = {name: summarize(rows, dataset_version=dataset_version,
                               config={"model": baseline_config.model,
                                       "revision": baseline_config.model_revision,
                                       "temperature": baseline_config.temperature,
                                       "seed": baseline_config.seed,
                                       "max_tokens": baseline_config.max_tokens,
                                       "input_policy": "rag_index" if name.startswith("rag_")
                                       else "request_only_base"})
               for name, rows in output.items()}
    for name, rows in output.items():
        reports[name]["performance"] = _performance_slices(rows)
    return {"rows": output, "reports": reports,
            "same_cases_and_decoding": True, "dataset_version": dataset_version}


def _stats(values: list[object], total: int) -> dict:
    known = sorted(value for value in values if type(value) in (int, float) and
                   math.isfinite(value) and value >= 0)
    if not known:
        return {"observed": 0, "missing": total, "mean": None, "p50": None,
                "p95": None, "display": "N/A"}
    return {"observed": len(known), "missing": total - len(known),
            "mean": sum(known) / len(known),
            "p50": known[math.ceil(0.50 * len(known)) - 1],
            "p95": known[math.ceil(0.95 * len(known)) - 1]}


def _performance(rows: list[dict]) -> dict:
    return {"N": len(rows),
            "model_latency_ms": _stats([row.get("latency_ms") for row in rows], len(rows)),
            "retrieval_latency_ms": _stats([row.get("routing", {}).get("retrieval_latency_ms")
                                           for row in rows], len(rows)),
            "prompt_tokens_local": _stats([row.get("prompt_tokens_local") for row in rows], len(rows)),
            "prompt_token_delta": _stats([row.get("prompt_token_delta") for row in rows], len(rows)),
            "provider_input_tokens": _stats([(row.get("usage") or {}).get("prompt_tokens")
                                             for row in rows], len(rows)),
            "provider_output_tokens": _stats([(row.get("usage") or {}).get("completion_tokens")
                                              for row in rows], len(rows))}


def _performance_slices(rows: list[dict]) -> dict:
    modes = sorted({row["mode"] for row in rows})
    classes = sorted({value for row in rows for value in row.get("strata", [])})
    return {"overall": _performance(rows),
            "by_mode": {mode: _performance([row for row in rows if row["mode"] == mode])
                        for mode in modes},
            "by_input_class": {value: _performance([row for row in rows if value in row.get("strata", [])])
                               for value in classes}}


def run_rag_baseline(database: Path, gold_dir: Path, index_dir: Path, catalog: Path,
                     tokenizer_dir: Path, environment: Path, baseline_config: BaselineConfig,
                     routing_config: RoutingConfig, output_root: Path, version: str, *,
                     runner_factory=OpenAICompatibleRunner) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid T14 evaluation version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T14 evaluation version already exists")
    if not database.is_file():
        raise ValueError("T03 source database is absent")
    gold, exclusion, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
    for row in gold:
        FinalReview.model_validate(row["final"])
    documents, index_config, index_manifest = load_index(index_dir)
    if (index_manifest.get("experiment_eligible") is not True or
            index_manifest.get("purpose") != "experiment" or
            index_manifest.get("gold_manifest_sha256") != gold_sha or
            index_manifest.get("query_count", 0) < 100):
        raise ValueError("T13 index is not eligible for this frozen Gold experiment")
    aliases, catalog_sha = alias_map(catalog)
    if catalog_sha != index_manifest["catalog_sha256"]:
        raise ValueError("T13 catalog differs from index snapshot")
    connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        gold_sources = [_record_text(row, connection)[0] for row in gold]
        sources, families, hashes, gold_texts = _blocked_gold(gold, exclusion, connection)
        gold_name_keys = {aliases.get(normalized_name(row["request"].get("dish_name") or ""),
                                     normalized_name(row["request"].get("dish_name") or ""))
                          for row in gold if row.get("source") is None}
        for document in documents:
            if document["name_key"] in gold_name_keys:
                raise ValueError("T13 index leaks an equivalent source-free Gold query")
            _leakage_checks([{"source_key": (document["source_id"], document["source_version"]),
                             "family_id": document["family_id"], "raw_hash": document["raw_hash"],
                             "request_sha256": document["request_sha256"],
                             "source_text": _source_text(document), "request": {}, "split": "index"}],
                            gold_texts, (sources, families, hashes),
                            index_config.near_duplicate_threshold, aliases, gold_name_keys)
    finally:
        connection.close()
    tokenizer, tokenizer_pin = load_pinned_tokenizer(tokenizer_dir, environment)
    with runner_factory(baseline_config) as runner:
        run = evaluate_base_and_rag(gold, gold_sources, documents, aliases, index_config,
                                    routing_config, baseline_config, tokenizer, runner,
                                    dataset_version=gold_manifest["version"])
        execution = getattr(runner, "execution_provenance", None)
    if (_gold_snapshot(gold_dir)[3] != gold_sha or
            load_index(index_dir)[2]["documents_sha256"] != index_manifest["documents_sha256"]):
        raise ValueError("Gold or index snapshot changed during T14 evaluation")
    output_root.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    files = {}
    for name, rows in run["rows"].items():
        path = target / f"{name}.jsonl"
        path.write_text("".join(json.dumps({key: value for key, value in row.items()
                                             if not key.startswith("_")},
                                            ensure_ascii=False, sort_keys=True) + "\n"
                                for row in rows), encoding="utf-8")
        files[path.name] = {"count": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        report_path = target / f"{name}-report.json"
        report_path.write_text(json.dumps(run["reports"][name],
            ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        files[report_path.name] = {"sha256": hashlib.sha256(report_path.read_bytes()).hexdigest()}
    manifest = {"routing_version": ROUTING_VERSION, "version": version,
                "rules_provenance": rules_provenance(),
                "gold_version": gold_manifest["version"], "gold_manifest_sha256": gold_sha,
                "index_version": index_manifest["version"],
                "index_documents_sha256": index_manifest["documents_sha256"],
                "context_prompt_version": CONTEXT_PROMPT_VERSION,
                "context_prompt_sha256": CONTEXT_PROMPT_SHA256,
                "baseline_config": baseline_config.model_dump(mode="json"),
                "execution": execution,
                "routing_config": routing_config.model_dump(mode="json"),
                "tokenizer": tokenizer_pin, "same_cases_and_decoding": True,
                "case_count": len(gold), "files": files,
                "purpose": "evaluation_only_no_training_or_rag_examples",
                "training_eligible": False,
                "real_human_correctness_review_complete": False}
    (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False,
                                                   sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return manifest
