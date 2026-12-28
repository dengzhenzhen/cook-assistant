"""Verified T11 validation inputs and native T16 execution bindings."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote

from .evaluation import EVALUATION_VERSION, BaselineConfig
from .gold_review import ReviewRecord
from .metrics_provenance import rules_provenance
from .native_baseline import PinnedNativeTextRunner
from .output_contract import DirectOutput, LayeredOutput, convert_direct, convert_layered
from .pilot_training import _file_sha, _snapshot
from .rag_index import load_index
from .rag_routing import (
    CONTEXT_PROMPT_SHA256,
    ROUTING_VERSION,
    RoutingConfig,
    _source_text,
    evaluate_base_and_rag,
)
from .split_pack import (
    _blocked_gold,
    _gold_snapshot,
    _leakage_checks,
    _record_text,
    alias_map,
    load_pinned_tokenizer,
    normalized_name,
)
from .training_protocol import (
    PROMPT_SHA256,
    SCHEMA_SHA256,
    expected_answer,
    messages,
    validate_answer,
)

VALIDATION_VERSION = "t16-validation-input-1"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode()


def _identity(record: dict) -> tuple:
    source = record.get("source")
    return (record["request_sha256"], source["source_id"], source["source_version"]) if source else (
        record["request_sha256"], None, None)


def validation_snapshot(pack_dir: Path, reviews_file: Path, *, expected_route: str | None = None
                        ) -> tuple[list[dict], list[str | None], dict]:
    """Bind each unaugmented T11 validation example to its audited T10 review."""
    manifest, files, manifest_sha = _snapshot(pack_dir)
    review_bytes = reviews_file.read_bytes()
    if (manifest.get("training_eligible") is not True or
            manifest.get("review_records_sha256") != _sha(review_bytes) or
            manifest.get("split_counts", {}).get("validation") != len(files["validation.jsonl"]) or
            not files["validation.jsonl"]):
        raise ValueError("T11 validation pack/review snapshot is ineligible")
    records = [json.loads(line) for line in review_bytes.splitlines() if line]
    by_identity = {}
    for record in records:
        ReviewRecord.model_validate(record)
        if (record["final"]["decision"] != "approved" or
                record["request_provenance"]["kind"] == "self_authored_fixture"):
            raise ValueError("T11 validation review is unapproved or simulated")
        key = _identity(record)
        if key in by_identity:
            raise ValueError("duplicate reviewed validation identity")
        by_identity[key] = record
    gold, sources = [], []
    seen = set()
    for sample in files["validation.jsonl"]:
        source_key = sample.get("source_key")
        if source_key is not None and (not isinstance(source_key, list) or len(source_key) != 2):
            raise ValueError("invalid T11 validation source key")
        key = (sample["request_sha256"], *(source_key or [None, None]))
        record = by_identity.get(key)
        source_text = sample.get("source_text")
        if (record is None or key in seen or sample.get("split") != "validation" or
                sample.get("augmented") is not False or
                sample.get("request") != record["request"] or
                (expected_route is not None and sample.get("route") != expected_route) or
                (record["final"]["kind"] == "recipe" and record["final"]["route"] !=
                 sample.get("route")) or
                sample.get("prompt_sha256") != PROMPT_SHA256 or
                sample.get("response_schema_sha256") != SCHEMA_SHA256 or
                (source_text is not None and (not isinstance(source_text, str) or
                 sample.get("raw_hash") != _sha(source_text.encode()))) or
                (record.get("source") is None and source_text is not None) or
                (record.get("source") is not None and
                 (source_text is None or record["source"]["raw_hash"] != sample["raw_hash"])) or
                sample.get("messages") != [*messages(record["request"], source_text,
                                                       sample["route"]),
                                            {"role": "assistant", "content": _json(
                                                expected_answer(record["final"])).decode()}]):
            raise ValueError("T11 validation example does not match audited review")
        seen.add(key)
        validate_answer(source_text, sample["route"], expected_answer(record["final"]))
        gold.append(record)
        sources.append(source_text)
    evidence = {"version": VALIDATION_VERSION, "pack_manifest_sha256": manifest_sha,
                "review_records_sha256": _sha(review_bytes),
                "gold_exclusion_manifest_sha256": manifest["gold_manifest_sha256"],
                "case_count": len(gold), "identities_sha256": _sha(_json(sorted(seen)))}
    evidence["dataset_sha256"] = _sha(_json(evidence))
    return gold, sources, evidence


def validation_pair(pack_dirs: dict[str, Path], review_files: dict[str, Path]) -> tuple[
        list[dict], list[str | None], dict]:
    if set(pack_dirs) != {"direct", "layered"} or set(review_files) != set(pack_dirs):
        raise ValueError("T16 validation requires both independently reviewed T11 route packs")
    direct, texts, direct_pin = validation_snapshot(pack_dirs["direct"], review_files["direct"],
                                                   expected_route="direct")
    layered, other_texts, layered_pin = validation_snapshot(pack_dirs["layered"],
                                            review_files["layered"], expected_route="layered")
    def identity(record: dict) -> tuple:
        metrics = record["final"]["metrics"]
        semantic_labels = tuple(tuple(sorted((item["state"], item.get("normalized_value") or "")
                                     for item in metrics[name])) for name in (
            "ingredient_entities", "quantity_units", "durations", "critical_edges",
            "continuous_groups"))
        return (_identity(record), record["request"], record["strata"],
                record.get("challenge_tags", []), record["final"]["kind"],
                record["final"]["expected_status"],
                record["final"].get("expected_error_code"), semantic_labels)

    if ([identity(row) for row in direct] != [identity(row) for row in layered] or
            texts != other_texts or direct_pin["gold_exclusion_manifest_sha256"] !=
            layered_pin["gold_exclusion_manifest_sha256"]):
        raise ValueError("T11 direct/layered validation sources or labels differ")
    for direct_record, layered_record, source_text in zip(direct, layered, texts, strict=True):
        if direct_record["final"]["kind"] == "non_success":
            left, right = direct_record["final"], layered_record["final"]
            if (left.get("output") is not None or right.get("output") is not None or
                    left.get("insufficient_reason") != right.get("insufficient_reason") or
                    left.get("insufficient_evidence", []) != right.get(
                        "insufficient_evidence", [])):
                raise ValueError("T11 direct/layered validation sources or labels differ")
        else:
            if source_text is None:
                raise ValueError("T11 validation recipe needs a source")
            direct_recipe = convert_direct(source_text, DirectOutput.model_validate(
                direct_record["final"]["output"]))
            layered_recipe = convert_layered(source_text, LayeredOutput.model_validate(
                layered_record["final"]["output"]))
            if direct_recipe.model_dump(mode="json") != layered_recipe.model_dump(mode="json"):
                raise ValueError("T11 direct/layered reviewed recipe truths differ")
    pin = {"version": VALIDATION_VERSION, "direct": direct_pin, "layered": layered_pin,
           "case_count": len(direct)}
    pin["dataset_sha256"] = _sha(_json(pin))
    return direct, texts, pin


class VerifiedAdapterRunner(PinnedNativeTextRunner):
    """Load an actual LoRA adapter onto the pinned native base before inference."""

    def __init__(self, *args, adapter_dir: Path, pilot_manifest: Path,
                 expected_route: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.adapter_dir = adapter_dir
        self.pilot_manifest_path = pilot_manifest
        if expected_route not in {"direct", "layered"}:
            raise ValueError("unknown T16 adapter route")
        self.expected_route = expected_route

    def __enter__(self):
        manifest = json.loads(self.pilot_manifest_path.read_text(encoding="utf-8"))
        trainer = manifest.get("trainer") or {}
        weight = self.adapter_dir / "adapter_model.safetensors"
        config_path = self.adapter_dir / "adapter_config.json"
        if (manifest.get("real_model_training") is not True or
                manifest.get("execution_scope") != "FULL_PILOT" or
                manifest.get("route") != self.expected_route or
                trainer.get("adapter_model_sha256") != _file_sha(weight) or
                trainer.get("adapter_config_sha256") != _file_sha(config_path) or
                manifest.get("preflight", {}).get("model", {}).get("revision") !=
                self.config.model_revision):
            raise ValueError("T16 adapter differs from full T15 pilot artifacts")
        adapter_config = json.loads(config_path.read_text(encoding="utf-8"))
        if (adapter_config.get("peft_type") != "LORA" or
                adapter_config.get("task_type") != "CAUSAL_LM" or
                adapter_config.get("base_model_name_or_path") not in {
                    self.config.model, str(self.model_dir), str(self.model_dir.resolve())}):
            raise ValueError("T16 adapter config does not match pinned base")
        super().__enter__()
        try:
            from peft import PeftModel

            self.model = PeftModel.from_pretrained(self.model, self.adapter_dir,
                                                   is_trainable=False)
            self.model.eval()
        except Exception:
            self.model = None
            raise
        self.execution_provenance["adapter_sha256"] = _file_sha(weight)
        self.execution_provenance["adapter_config_sha256"] = _file_sha(config_path)
        self.execution_provenance["pilot_manifest_sha256"] = _file_sha(self.pilot_manifest_path)
        self.execution_provenance["adapter_route"] = self.expected_route
        return self


def verified_route_execution(runner: PinnedNativeTextRunner) -> dict:
    """Capture evidence while the actual route-specific model remains loaded."""
    if not isinstance(runner, PinnedNativeTextRunner) or runner.model is None:
        raise ValueError("T16 binding requires a live loaded native runner")
    execution = dict(runner.execution_provenance)
    if (execution.get("status") != "VERIFIED_NATIVE_TEXT_EXECUTION" or
            execution.get("backend") != "transformers_native_text" or
            execution.get("runner_sha256") != _file_sha(Path(__file__).with_name(
                "native_baseline.py"))):
        raise ValueError("T16 requires actual pinned native runner provenance")
    return execution


def verified_binding(manifest: dict, *, stage: str, validation_evidence: dict | None = None,
                     gold_dir: Path | None = None) -> dict:
    """Derive arm fields from route-specific, live-captured execution records."""
    if stage == "validation":
        if (gold_dir is not None or not isinstance(validation_evidence, dict) or
                validation_evidence.get("version") != VALIDATION_VERSION):
            raise ValueError("T16 validation requires the verified T11 split snapshot")
        dataset_sha = validation_evidence["dataset_sha256"]
    elif stage == "final":
        if validation_evidence is not None or gold_dir is None:
            raise ValueError("T16 final requires frozen T10 Gold")
        _, _, _, dataset_sha = _gold_snapshot(gold_dir)
        if manifest.get("gold_manifest_sha256") != dataset_sha:
            raise ValueError("T16 run is for another frozen Gold")
    else:
        raise ValueError("unknown T16 evaluation stage")
    executions = manifest.get("execution_by_route")
    config = manifest.get("baseline_config", manifest.get("config"))
    if (not isinstance(executions, dict) or set(executions) != {"direct", "layered"} or
            not isinstance(config, dict)):
        raise ValueError("T16 requires both route-specific execution records")
    if any(execution.get("model") != config.get("model") or
           execution.get("revision") != config.get("model_revision") or
           execution.get("status") != "VERIFIED_NATIVE_TEXT_EXECUTION" or
           execution.get("backend") != "transformers_native_text" or
           execution.get("runner_sha256") != _file_sha(Path(__file__).with_name(
               "native_baseline.py")) for execution in executions.values()):
        raise ValueError("T16 run model differs from actual native execution")
    if (not executions["direct"].get("profile_sha256") or
            executions["direct"].get("profile_sha256") != executions["layered"].get(
                "profile_sha256") or not isinstance(manifest.get("tokenizer"), dict)):
        raise ValueError("T16 route model profile or tokenizer differs")
    adapter_sha = {route: execution.get("adapter_sha256") for route, execution in executions.items()}
    if any(value is not None for value in adapter_sha.values()) and (
            manifest.get("adapter_sha256") != adapter_sha or any(
                not execution.get("pilot_manifest_sha256") for execution in executions.values())):
        raise ValueError("T16 adapter was not loaded and bound by the native runner")
    index_sha = manifest.get("index_documents_sha256")
    rag = "routing_version" in manifest
    if rag != bool(index_sha):
        raise ValueError("T16 index differs from routing execution")
    decoding = {key: config.get(key) for key in ("temperature", "seed", "max_tokens",
                                                "timeout_seconds")}
    return {"dataset_role": stage, "dataset_sha256": dataset_sha,
            "base_model_revision": config["model_revision"],
            "backend_sha256": executions["direct"]["runner_sha256"],
            "profile_sha256": executions["direct"]["profile_sha256"],
            "tokenizer_sha256": _sha(_json(manifest["tokenizer"])),
            "prompt_sha256": CONTEXT_PROMPT_SHA256 if rag else PROMPT_SHA256,
            "decoding_sha256": _sha(_json(decoding)),
            "model_input_policy": "rag_index" if rag else "request_only_base",
            "adapter_sha256": adapter_sha if any(adapter_sha.values()) else None,
            "index_sha256": index_sha}


def verify_recorded_manifest(manifest: dict) -> None:
    """Reject an arm whose claimed binding differs from persisted runner evidence."""
    binding = manifest.get("ablation_binding")
    executions = manifest.get("execution_by_route")
    config = manifest.get("baseline_config", manifest.get("config"))
    if (not isinstance(binding, dict) or not isinstance(executions, dict) or
            set(executions) != {"direct", "layered"} or not isinstance(config, dict)):
        raise ValueError("T16 run lacks actual execution provenance")
    rag = "routing_version" in manifest
    stage = binding.get("dataset_role")
    if stage == "validation":
        evidence = manifest.get("validation_evidence")
        if (not isinstance(evidence, dict) or evidence.get("version") != VALIDATION_VERSION or
                evidence.get("dataset_sha256") != binding.get("dataset_sha256") or
                evidence.get("case_count") != manifest.get("case_count") or
                manifest.get("gold_manifest_sha256") is not None):
            raise ValueError("T16 validation run is not bound to T11 snapshot")
    elif stage == "final":
        if (manifest.get("gold_manifest_sha256") != binding.get("dataset_sha256") or
                manifest.get("validation_evidence") is not None):
            raise ValueError("T16 final run is not bound to T10 Gold")
    else:
        raise ValueError("T16 run has no valid dataset role")
    adapter = {route: execution.get("adapter_sha256") for route, execution in executions.items()}
    if (any(execution.get("status") != "VERIFIED_NATIVE_TEXT_EXECUTION" or
            execution.get("backend") != "transformers_native_text" or
            execution.get("runner_sha256") != _file_sha(Path(__file__).with_name(
                "native_baseline.py")) or execution.get("revision") != config.get(
                "model_revision") or execution.get("model") != config.get("model")
            for execution in executions.values()) or
            any(execution.get("adapter_sha256") and execution.get("adapter_route") != route
                for route, execution in executions.items()) or
            (any(adapter.values()) and (manifest.get("adapter_sha256") != adapter or any(
                not execution.get("pilot_manifest_sha256") for execution in executions.values())))):
        raise ValueError("T16 runner or loaded adapter evidence differs from report")
    if (not executions["direct"].get("profile_sha256") or
            executions["direct"].get("profile_sha256") != executions["layered"].get(
                "profile_sha256") or not isinstance(manifest.get("tokenizer"), dict)):
        raise ValueError("T16 route profile or tokenizer evidence differs")
    decoding = {key: config.get(key) for key in ("temperature", "seed", "max_tokens",
                                                "timeout_seconds")}
    expected = {"dataset_role": stage, "dataset_sha256": binding["dataset_sha256"],
                "base_model_revision": config["model_revision"],
                "backend_sha256": executions["direct"]["runner_sha256"],
                "profile_sha256": executions["direct"]["profile_sha256"],
                "tokenizer_sha256": _sha(_json(manifest["tokenizer"])),
                "prompt_sha256": CONTEXT_PROMPT_SHA256 if rag else PROMPT_SHA256,
                "decoding_sha256": _sha(_json(decoding)),
                "model_input_policy": "rag_index" if rag else "request_only_base",
                "adapter_sha256": adapter if any(adapter.values()) else None,
                "index_sha256": manifest.get("index_documents_sha256") if rag else None}
    if binding != expected:
        raise ValueError("T16 self-declared binding differs from execution record")


def _static_adapter_shas(artifacts: dict[str, tuple[Path, Path]],
                         baseline: BaselineConfig) -> dict[str, str]:
    if set(artifacts) != {"direct", "layered"}:
        raise ValueError("T16 needs both route-specific adapter artifacts")
    result = {}
    for route, (directory, pilot_path) in artifacts.items():
        pilot = json.loads(pilot_path.read_text(encoding="utf-8"))
        trainer = pilot.get("trainer") or {}
        weight = directory / "adapter_model.safetensors"
        config_path = directory / "adapter_config.json"
        weight_sha = _file_sha(weight)
        if (pilot.get("real_model_training") is not True or
                pilot.get("execution_scope") != "FULL_PILOT" or
                pilot.get("route") != route or
                pilot.get("preflight", {}).get("model", {}).get("revision") !=
                baseline.model_revision or
                trainer.get("adapter_model_sha256") != weight_sha or
                trainer.get("adapter_config_sha256") != _file_sha(config_path)):
            raise ValueError("T16 route adapter differs from its frozen T15 pilot")
        result[route] = weight_sha
    return result


def _final_static_preflight(report: dict, freeze: dict, gold: list[dict],
                            baseline: BaselineConfig, profile: dict,
                            index_sha: str, variant: str,
                            adapter_artifacts: dict[str, tuple[Path, Path]] | None,
                            expected_model: str = "Qwen/Qwen3-0.6B") -> None:
    """Check frozen selection against files and config before model/adapter load."""
    from .ablation import GROUPS, VERSION, _report_case_ids
    from .model_comparison import _case_ids

    candidate = freeze["candidate"]
    runs = report.get("runs")
    if (candidate not in GROUPS or report.get("version") != VERSION or
            report.get("status") != "REVIEW_REQUIRED" or
            report.get("stage") != "validation" or report.get("rules_provenance") !=
            rules_provenance() or not isinstance(runs, dict) or set(runs) != set(GROUPS) or
            freeze.get("validation_dataset_sha256") != report.get("dataset_sha256") or
            freeze.get("candidate_binding") != runs[candidate].get("binding") or
            freeze.get("candidate_run_manifest_sha256") != runs[candidate].get(
                "manifest_sha256") or
            freeze.get("validation_case_ids") != sorted(_report_case_ids(report))):
        raise ValueError("T16 frozen candidate differs from validated selection report")
    if set(_case_ids(gold)) & set(freeze["validation_case_ids"]):
        raise ValueError("T16 validation case identity overlaps frozen Gold")
    chosen = runs[variant]["binding"]
    decoding = {key: getattr(baseline, key) for key in ("temperature", "seed", "max_tokens",
                                                     "timeout_seconds")}
    expected_common = {"base_model_revision": baseline.model_revision,
                       "backend_sha256": _file_sha(Path(__file__).with_name(
                           "native_baseline.py")),
                       "profile_sha256": _sha(_json(profile)),
                       "decoding_sha256": _sha(_json(decoding))}
    if (baseline.model != expected_model or
            profile.get("repo") != baseline.model or
            profile.get("revision") != baseline.model_revision or
            profile.get("compatibility_status") != "locally_verified" or
            any(any(binding.get(key) != value for key, value in expected_common.items())
                for binding in (runs[group]["binding"] for group in GROUPS)) or
            any(runs[group]["binding"].get("prompt_sha256") != (
                CONTEXT_PROMPT_SHA256 if group.endswith("rag") else PROMPT_SHA256) or
                runs[group]["binding"].get("index_sha256") != (
                    index_sha if group.endswith("rag") else None) or
                runs[group]["binding"].get("dataset_role") != "validation" or
                runs[group]["binding"].get("dataset_sha256") != report["dataset_sha256"]
                for group in GROUPS) or
            any(runs[group]["binding"].get("adapter_sha256") is not None
                for group in ("base", "base_rag")) or
            runs["finetuned"]["binding"].get("adapter_sha256") != runs[
                "finetuned_rag"]["binding"].get("adapter_sha256")):
        raise ValueError("T16 final model, profile, decoding, prompt or index changed")
    if variant == "finetuned":
        if adapter_artifacts is None or _static_adapter_shas(adapter_artifacts, baseline) != chosen.get(
                "adapter_sha256"):
            raise ValueError("T16 final route adapters differ from validation freeze")
    elif adapter_artifacts is not None or chosen.get("adapter_sha256") is not None:
        raise ValueError("T16 base final run must not supply an adapter")


def _write_run(directory: Path, rows: dict[str, list[dict]], reports: dict[str, dict],
               manifest: dict) -> None:
    directory.mkdir()
    files = {}
    for name, entries in rows.items():
        path = directory / f"{name}.jsonl"
        path.write_bytes(b"".join(_json({key: value for key, value in entry.items()
                                         if not key.startswith("_")}) + b"\n" for entry in entries))
        files[path.name] = {"count": len(entries), "sha256": _file_sha(path)}
        report_path = directory / f"{name}-report.json"
        report_path.write_bytes(_json(reports[name]) + b"\n")
        files[report_path.name] = {"sha256": _file_sha(report_path)}
    manifest["files"] = files
    (directory / "manifest.json").write_bytes(_json(manifest) + b"\n")


def run_paired_ablation(*, stage: str, database: Path | None,
                        pack_dirs: dict[str, Path] | None, review_files: dict[str, Path] | None,
                        gold_dir: Path | None, index_dir: Path, catalog: Path,
                        tokenizer_dir: Path, environment: Path, baseline: BaselineConfig,
                        routing: RoutingConfig, runner_factory, variant: str,
                        output_root: Path, version: str,
                        validation_report: Path | None = None,
                        validation_freeze: Path | None = None,
                        profile: dict | None = None,
                        adapter_artifacts: dict[str, tuple[Path, Path]] | None = None,
                        expected_model: str = "Qwen/Qwen3-0.6B") -> dict:
    """Execute one base/adapter pair, each with and without RAG, after all input gates."""
    if (variant not in {"base", "finetuned"} or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version) or
            (output_root / version).exists()):
        raise ValueError("invalid or existing T16 run version")
    if expected_model not in {"Qwen/Qwen3-0.6B", "Qwen/Qwen3.5-0.8B"} or (
            baseline.model != expected_model):
        raise ValueError("T16/T23 matrix requires its separately pinned student model")
    if stage == "final":
        if validation_report is None or validation_freeze is None:
            raise ValueError("final Gold inference requires prior frozen validation decision")
        from .ablation import VERSION

        report = json.loads(validation_report.read_text(encoding="utf-8"))
        freeze = json.loads(validation_freeze.read_text(encoding="utf-8"))
        payload = {key: value for key, value in freeze.items() if key != "freeze_sha256"}
        if (report.get("version") != VERSION or report.get("stage") != "validation" or
                report.get("status") != "REVIEW_REQUIRED" or
                freeze.get("version") != VERSION or
                freeze.get("validation_report_sha256") != _sha(_json(report)) or
                freeze.get("freeze_sha256") != _sha(_json(payload)) or
                freeze.get("candidate") not in {"base", "base_rag", "finetuned",
                                                "finetuned_rag"}):
            raise ValueError("validation selection is absent, changed or incomplete")
        if (not isinstance(freeze.get("candidate_binding"), dict) or
                freeze["candidate_binding"].get("base_model_revision") !=
                baseline.model_revision):
            raise ValueError("T16 frozen model revision differs from requested configuration")
    elif validation_report is not None or validation_freeze is not None:
        raise ValueError("validation run must not consume a final selection")
    if stage == "validation":
        if gold_dir is not None or database is not None or pack_dirs is None or review_files is None:
            raise ValueError("validation uses T11 reviewed packs only")
        gold, source_texts, evidence = validation_pair(pack_dirs, review_files)
        dataset_version = evidence["dataset_sha256"]
        exclusion_sha = evidence["direct"]["gold_exclusion_manifest_sha256"]
        blocked_sources = {(record["source"]["source_id"], record["source"]["source_version"])
                           for record in gold if record.get("source")}
        blocked_families = {record["source"]["family_id"] for record in gold if record.get("source")}
        blocked_hashes = {record["source"]["raw_hash"] for record in gold if record.get("source")}
        blocked_hashes.update(record["request_sha256"] for record in gold if not record.get("source"))
        texts = [source or row["request"].get("dish_name", "")
                 for row, source in zip(gold, source_texts, strict=True)]
    elif stage == "final":
        if pack_dirs is not None or review_files is not None or gold_dir is None or not database:
            raise ValueError("final uses frozen T10 Gold and the source database")
        gold, exclusion, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
        connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            source_texts = [_record_text(row, connection)[0] for row in gold]
            blocked_sources, blocked_families, blocked_hashes, texts = _blocked_gold(
                gold, exclusion, connection)
        finally:
            connection.close()
        evidence = None
        dataset_version = gold_manifest["version"]
        exclusion_sha = gold_sha
        if freeze["validation_dataset_sha256"] == gold_sha:
            raise ValueError("validation and Gold datasets overlap")
    else:
        raise ValueError("unknown T16 evaluation stage")
    documents, index_config, index_manifest = load_index(index_dir)
    if (index_manifest.get("experiment_eligible") is not True or
            index_manifest.get("purpose") != "experiment" or
            index_manifest.get("gold_manifest_sha256") != exclusion_sha or
            index_manifest.get("query_count", 0) < 100):
        raise ValueError("T13 index is not eligible for this excluded Gold snapshot")
    if stage == "final":
        if not isinstance(profile, dict):
            raise ValueError("T16 final requires a pinned native profile before model load")
        _final_static_preflight(report, freeze, gold, baseline, profile,
                                index_manifest["documents_sha256"], variant,
                                adapter_artifacts, expected_model)
    aliases, catalog_sha = alias_map(catalog)
    if catalog_sha != index_manifest["catalog_sha256"]:
        raise ValueError("T13 catalog changed")
    blocked_names = {aliases.get(normalized_name(row["request"].get("dish_name") or ""),
                                 normalized_name(row["request"].get("dish_name") or ""))
                     for row in gold if row.get("source") is None}
    for document in documents:
        if document["name_key"] in blocked_names:
            raise ValueError("T13 index leaks a source-free validation/Gold name")
        _leakage_checks([{"source_key": (document["source_id"], document["source_version"]),
                          "family_id": document["family_id"], "raw_hash": document["raw_hash"],
                          "request_sha256": document["request_sha256"],
                          "source_text": _source_text(document), "request": {}, "split": "index"}],
                        texts, (blocked_sources, blocked_families, blocked_hashes),
                        index_config.near_duplicate_threshold, aliases, blocked_names)
    if expected_model == "Qwen/Qwen3.5-0.8B":
        from .t23_training import load_qwen35_text_tokenizer

        tokenizer, tokenizer_pin = load_qwen35_text_tokenizer(tokenizer_dir, environment)
    else:
        tokenizer, tokenizer_pin = load_pinned_tokenizer(tokenizer_dir, environment)
    combined = {"rows": {}, "reports": {}}
    executions = {}
    for route in ("direct", "layered"):
        with runner_factory(baseline, route) as runner:
            execution = verified_route_execution(runner)
            if variant == "finetuned" and (not execution.get("adapter_sha256") or
                    execution.get("adapter_route") != route):
                raise ValueError("fine-tuned route did not actually load its adapter: " + route)
            if variant == "base" and execution.get("adapter_sha256"):
                raise ValueError("base route unexpectedly loaded an adapter")
            partial = evaluate_base_and_rag(gold, source_texts, documents, aliases, index_config,
                                            routing, baseline, tokenizer, runner,
                                            dataset_version=dataset_version, routes=(route,))
            combined["rows"].update(partial["rows"])
            combined["reports"].update(partial["reports"])
            executions[route] = execution
    adapter_shas = {route: execution.get("adapter_sha256")
                    for route, execution in executions.items()}
    common = {"rules_provenance": rules_provenance(), "case_count": len(gold),
              "execution_by_route": executions, "tokenizer": tokenizer_pin,
              "validation_evidence": evidence,
              "gold_version": dataset_version if stage == "final" else None,
              "gold_manifest_sha256": exclusion_sha if stage == "final" else None}
    base_manifest = {**common, "evaluation_version": EVALUATION_VERSION,
                     "config": baseline.model_dump(mode="json")}
    rag_manifest = {**common, "routing_version": ROUTING_VERSION,
                    "baseline_config": baseline.model_dump(mode="json"),
                    "routing_config": routing.model_dump(mode="json"),
                    "index_documents_sha256": index_manifest["documents_sha256"],
                    "context_prompt_sha256": CONTEXT_PROMPT_SHA256}
    if variant == "finetuned":
        base_manifest["adapter_sha256"] = adapter_shas
        rag_manifest["adapter_sha256"] = adapter_shas
    for manifest in (base_manifest, rag_manifest):
        manifest["ablation_binding"] = verified_binding(manifest, stage=stage,
            validation_evidence=evidence, gold_dir=gold_dir)
    if stage == "validation":
        if validation_pair(pack_dirs, review_files)[2] != evidence:
            raise ValueError("T11 validation changed during inference")
    elif _gold_snapshot(gold_dir)[3] != exclusion_sha:
        raise ValueError("T10 Gold changed during inference")
    if load_index(index_dir)[2]["documents_sha256"] != index_manifest["documents_sha256"]:
        raise ValueError("T13 index changed during inference")
    for rows in combined["rows"].values():
        for row, reference in zip(rows, gold, strict=True):
            row["request"] = reference["request"]
    target = output_root / version
    output_root.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    base_name = variant
    rag_name = variant + "_rag"
    _write_run(target / base_name,
               {route: combined["rows"]["base_" + route] for route in ("direct", "layered")},
               {route: combined["reports"]["base_" + route] for route in ("direct", "layered")},
               base_manifest)
    _write_run(target / rag_name,
               {"rag_" + route: combined["rows"]["rag_" + route] for route in ("direct", "layered")},
               {"rag_" + route: combined["reports"]["rag_" + route]
                for route in ("direct", "layered")}, rag_manifest)
    return {"version": version, "stage": stage, "variant": variant,
            "dataset_sha256": base_manifest["ablation_binding"]["dataset_sha256"],
            "case_count": len(gold), "base_dir": str(target / base_name),
            "rag_dir": str(target / rag_name)}
