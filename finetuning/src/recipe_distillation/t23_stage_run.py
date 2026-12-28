"""Run a fixed Qwen3.5 text export stage on real frozen Gold before human audit."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote

from .evaluation import BaselineConfig, evaluate_one, summarize
from .metrics_provenance import rules_provenance
from .pilot_training import _file_sha
from .split_pack import _gold_snapshot, _record_text
from .t17_export import _artifact, _json, _read
from .t17_regression import _expected_artifact
from .t17_stage_run import _GGUFStageRunner, _HFStageRunner
from .t23_export import EXPORT_VERSION
from .t23_training import (
    REPO,
    REVISION,
    load_qwen35_text_model,
    load_qwen35_text_tokenizer,
    verify_qwen35_text_files,
)
from .training_protocol import PROMPT_SHA256

RUN_VERSION = "t23-stage-run-1"
STAGES = {"adapter", "merged", "f16", "q8_0", "q5_k_m", "q4_k_m"}


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


class _TextStageRunner(_HFStageRunner):
    """Reuse T17 bounded native worker with Qwen3.5 text-only model loading."""

    def __init__(self, *args, profile_path: Path, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile_path = profile_path

    def __enter__(self):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        torch.set_num_threads(1)
        if self.stage == "adapter":
            pin = verify_qwen35_text_files(self.model_dir, self.profile_path)
            self.model = load_qwen35_text_model(self.model_dir, pin, torch)
            source = self.model_dir
            from peft import PeftModel

            self.model = PeftModel.from_pretrained(
                self.model, self.export_dir / "adapter_snapshot", is_trainable=False)
        else:
            source = self.export_dir / "merged_hf"
            self.model = AutoModelForCausalLM.from_pretrained(
                source, local_files_only=True, trust_remote_code=False, torch_dtype=torch.float32)
        self.tokenizer = AutoTokenizer.from_pretrained(source, local_files_only=True,
                                                       trust_remote_code=False)
        self.model.eval()
        self.torch = torch
        return self


def run_stage(*, stage: str, database: Path, gold_dir: Path, export_dir: Path,
              model_dir: Path, profile_path: Path, baseline: BaselineConfig,
              server: Path | None, output_root: Path, version: str,
              runner_factory=None) -> dict:
    """Persist actual row outputs; injected runners are explicitly SIMULATED."""
    if stage not in STAGES or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version):
        raise ValueError("invalid T23 export stage or report version")
    target = output_root / version
    if target.exists():
        raise FileExistsError("T23 export stage report version exists")
    manifest = _read(export_dir / "manifest.json")
    binding = manifest.get("inference_binding")
    route = manifest.get("route")
    if (manifest.get("export_version") != EXPORT_VERSION or
            route not in {"direct", "layered"} or not isinstance(binding, dict) or
            manifest.get("model", {}).get("repo") != REPO or
            baseline.model != REPO or baseline.model_revision != REVISION or
            binding.get("model_input_policy") != "request_only_base" or
            binding.get("prompt_sha256") != PROMPT_SHA256 or
            binding.get("base_model_revision") != REVISION or
            baseline.input_policy != "request_only_base" or baseline.temperature != 0):
        raise ValueError("T23 stage differs from selected 0.8B base prompt and model")
    decoding = {key: getattr(baseline, key) for key in (
        "temperature", "seed", "max_tokens", "timeout_seconds")}
    if _sha(_json(decoding)) != binding.get("decoding_sha256"):
        raise ValueError("T23 stage decoding differs from frozen matrix")
    if _file_sha(profile_path) != manifest["model"]["profile_sha256"] or any(
            _file_sha(model_dir / name) != item["sha256"] for name, item in manifest[
                "model"]["files"].items()):
        raise ValueError("T23 source checkpoint or profile changed")
    gold, _, gold_manifest, gold_sha = _gold_snapshot(gold_dir)
    if manifest.get("gold_manifest_sha256") != gold_sha or len(gold) < 300:
        raise ValueError("T23 stage needs the same 300+ real frozen Gold cases")
    _, tokenizer_pin = load_qwen35_text_tokenizer(model_dir, profile_path)
    if _sha(_json(tokenizer_pin)) != binding.get("tokenizer_sha256"):
        raise ValueError("T23 stage tokenizer differs from matrix execution")
    artifact_sha = _expected_artifact(export_dir, manifest, stage)
    if stage == "adapter":
        snapshot = export_dir / "adapter_snapshot"
        if any(_file_sha(snapshot / name) != item["sha256"] for name, item in manifest[
                "adapter"]["files"].items()):
            raise ValueError("T23 exported adapter snapshot changed")
    elif stage == "merged" and any(_file_sha(export_dir / "merged_hf" / name) != item[
            "sha256"] for name, item in manifest["merged_hf"].items()):
        raise ValueError("T23 merged text model changed")
    if stage not in {"adapter", "merged"} and (server is None or
            _artifact(server)["sha256"] != manifest["converter"]["server_sha256"]):
        raise ValueError("T23 fixed local llama-server is absent or changed")
    if not database.is_file():
        raise ValueError("T23 source database is absent")
    connection = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        truth_sources = [_record_text(row, connection)[0] for row in gold]
    finally:
        connection.close()
    input_sources = [row["request"]["text"] if row["request"]["mode"] == "extract_text"
                     else None for row in gold]
    scope = "SIMULATED" if runner_factory is not None else "REAL_LOCAL_EXECUTION"
    output_root.mkdir(parents=True, exist_ok=True)
    if runner_factory is None:
        if stage in {"adapter", "merged"}:
            def runner_factory():
                return _TextStageRunner(baseline, model_dir, export_dir, stage, manifest,
                                        profile_path=profile_path)
        else:
            artifact = export_dir / f"{stage}.gguf"
            def runner_factory():
                return _GGUFStageRunner(baseline, model_dir, artifact, server, output_root)
    with runner_factory() as runner:
        rows = [evaluate_one(row, source, route, runner, gold_source_text=truth,
                             input_policy="request_only_base")
                for row, source, truth in zip(gold, input_sources, truth_sources, strict=True)]
    if (_gold_snapshot(gold_dir)[3] != gold_sha or
            _expected_artifact(export_dir, _read(export_dir / "manifest.json"), stage) !=
            artifact_sha):
        raise ValueError("T23 frozen Gold or stage artifact changed during inference")
    for row, reference in zip(rows, gold, strict=True):
        row["request"] = reference["request"]
    target.mkdir()
    data = b"".join(_json({key: value for key, value in row.items() if not key.startswith("_")})
                    + b"\n" for row in rows)
    (target / f"{route}.jsonl").write_bytes(data)
    execution = {"stage": stage, "route": route, "evidence_scope": scope,
                 "model": REPO, "model_dir": str(model_dir.resolve()),
                 "artifact_sha256": artifact_sha, "model_revision": REVISION,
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
              "t23_execution": execution, "source_review_status": "HUMAN_AUDIT_PENDING",
              "summary": summarize(rows, dataset_version=gold_manifest["version"],
                                   config=execution)}
    (target / "manifest.json").write_bytes(_json(result) + b"\n")
    return result
