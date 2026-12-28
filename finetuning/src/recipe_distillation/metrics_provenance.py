"""Content fingerprint for T12 scoring, conversion and source-audit rules."""

from __future__ import annotations

import hashlib
import json
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RULE_FILES = (
    "finetuning/src/recipe_distillation/evaluation.py",
    "finetuning/src/recipe_distillation/source_support.py",
    "finetuning/src/recipe_distillation/output_contract.py",
    "finetuning/src/recipe_distillation/semantic_validation.py",
    "finetuning/src/recipe_distillation/training_protocol.py",
    "finetuning/src/recipe_distillation/response_schema.py",
    "finetuning/src/recipe_distillation/contract.py",
    "finetuning/src/recipe_distillation/split_pack.py",
    "finetuning/prompts/t11-system-v2.txt",
    "backend/service/completion_json.py",
    "backend/service/schemas.py",
    "backend/service/quantities.py",
    "backend/cook_scheduler/models.py",
    "backend/cook_scheduler/engine.py",
)


def rules_provenance() -> dict:
    files = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in RULE_FILES}
    dependencies = {name: version(name) for name in ("pydantic", "ortools")}
    content = {"format": "t12-rule-fingerprint-1", "files": files,
               "dependency_versions": dependencies}
    digest = hashlib.sha256(json.dumps(content, sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    return {**content, "sha256": digest}
