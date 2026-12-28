"""Offline, independent checks for the T02 partial environment delivery."""

import ast
import json
import subprocess
import sys
from pathlib import Path

import tomli

ROOT = Path(__file__).parents[2]
MANIFEST = json.loads((ROOT / "environment.json").read_text())
PROJECT = tomli.loads((ROOT / "pyproject.toml").read_text())
LOCK = tomli.loads((ROOT / "uv.lock").read_text())
LOCKED = {entry["name"]: entry["version"] for entry in LOCK["package"]}


def test_main_and_comparison_models_have_separate_pinned_identity():
    student = MANIFEST["student"]
    comparison = MANIFEST["comparison_student"]
    assert student["repo"] == "Qwen/Qwen3-0.6B"
    assert comparison["repo"] == "Qwen/Qwen3.5-0.8B"
    assert student["revision"] != comparison["revision"]
    assert len(student["revision"]) == len(comparison["revision"]) == 40
    assert student["chat_template_kwargs"] == {"enable_thinking": False}
    assert "non-thinking" in student["mode"]
    assert MANIFEST["development_host"]["production_target_cpu_known"] is False


def test_direct_dependency_versions_equal_lock_versions():
    dependencies = PROJECT["project"]["dependencies"] + PROJECT["dependency-groups"]["dev"]
    for pin in dependencies:
        name, version = pin.split("==", 1)
        assert LOCKED[name] == version


def test_pinned_model_and_tool_hashes_have_expected_shapes():
    student = MANIFEST["student"]
    assert all(len(student[key]) == 64 for key in (
        "config_sha256", "tokenizer_config_sha256", "chat_template_sha256",
    ))
    assert len(MANIFEST["llama_cpp"]["revision"]) == 40
    assert MANIFEST["local_teacher_candidate"]["downloaded"] is False
    assert MANIFEST["api_teacher"]["paid_api_invoked"] is False


def test_report_records_the_same_model_and_tool_revisions():
    report = (ROOT / "reports" / "t02.md").read_text()
    for section, key in (
        ("student", "revision"), ("comparison_student", "revision"),
        ("local_teacher_candidate", "revision"), ("llama_cpp", "revision"),
    ):
        assert MANIFEST[section][key] in report
    for key in ("config_sha256", "tokenizer_config_sha256", "chat_template_sha256"):
        assert MANIFEST["student"][key] in report
    assert MANIFEST["api_teacher"]["model"] in report


def test_smoke_script_is_syntactically_valid_and_help_is_lightweight():
    script = ROOT / "scripts" / "smoke_model.py"
    ast.parse(script.read_text())
    completed = subprocess.run(
        [sys.executable, str(script), "--help"], capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0
    assert "--manifest" in completed.stdout
    assert "--output" in completed.stdout


def test_smoke_cli_rejects_invalid_option_before_any_download():
    script = ROOT / "scripts" / "smoke_model.py"
    completed = subprocess.run(
        [sys.executable, str(script), "--definitely-invalid-qa-option"],
        capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 2
    assert "unrecognized arguments" in completed.stderr


def test_independent_lock_covers_documented_contract_test_runtime():
    # When README instructs running finetuning/tests with this separate environment,
    # its lock must include the backend import closure.
    # Importing recipe_distillation.contract imports cook_scheduler.__init__,
    # then engine.py, which imports ortools.sat.python.cp_model.
    readme = (ROOT / "README.md").read_text()
    if "finetuning/.venv/bin/python -m pytest" in readme:
        assert "ortools" in LOCKED
