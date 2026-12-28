"""Independent offline QA for pinned paired teacher outcomes."""

import hashlib
import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest
from finetuning.scripts import run_paired_teachers as runner_script
from finetuning.scripts.run_paired_teachers import _executor

from recipe_distillation.data_store import DataStore
from recipe_distillation.paired_experiment import (
    PairedRun,
    load_pinned_plan,
    verify_calibrated_cases,
)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture(tmp_path):
    proof = tmp_path / "proof.json"
    proof.write_text(json.dumps({"format_version": "t06-human-calibration-1",
                                 "calibration": {}, "t06_manifest_sha256": "a" * 64}))
    clean = tmp_path / "clean.jsonl"
    cases, rows = [], []
    for index in range(100):
        text = f"QA recipe {index}"
        source = f"qa-{index:03d}"
        row = {"source_id": source, "source_version": 1,
               "family_id": source, "task_id": f"clean-{index:03d}",
               "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
               "clean_hash": hashlib.sha256(text.encode()).hexdigest(),
               "clean_text": text}
        rows.append(row)
        cases.append({key: row[key] for key in (
            "source_id", "source_version", "family_id", "task_id", "raw_hash", "clean_hash")}
                     | {"sampling_stratum": "qa"})
    clean.write_text("".join(json.dumps(row) + "\n" for row in rows))
    plan = {"format": "t08-pair-input-plan-1", "status": "PREPARED_NOT_RUN",
            "proof_sha256": _sha(proof), "clean_sha256": _sha(clean), "cases": cases}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    providers = {name: {"provider": name, "config_sha256": "a" * 64,
                        "t19_plan_sha256": ("b" if name == "deepseek" else "c") * 64}
                 for name in ("deepseek", "ollama")}
    return plan_path, proof, clean, providers


def _run(tmp_path):
    plan_path, proof, clean, providers = _fixture(tmp_path)
    plan = load_pinned_plan(plan_path, proof, clean)
    return PairedRun(tmp_path / "out", plan, _sha(plan_path), providers)


def test_dry_prepare_never_calls_provider_and_keeps_100_denominators(tmp_path):
    paired = _run(tmp_path)
    summary = paired.prepare()
    assert not (paired.root / "outcomes").exists()
    assert summary["teacher_choice"] == "UNDECIDED"
    assert summary["human_field_adjudication"] == "PENDING"
    assert {name: (row["denominator"], row["recorded"], row["pending"])
            for name, row in summary["providers"].items()} == {
                "deepseek": (100, 0, 100), "ollama": (100, 0, 100)}


def test_interrupted_provider_resumes_without_repeating_saved_pair(tmp_path):
    paired = _run(tmp_path)
    calls = []
    interrupted = False

    def first(case):
        nonlocal interrupted
        calls.append(("deepseek", case["source_id"]))
        if case["source_id"] == "qa-001" and not interrupted:
            interrupted = True
            raise RuntimeError("offline interruption")
        return {"status": "candidate", "input_tokens": 3, "estimated_cost_usd": 0.1}

    def second(case):
        calls.append(("ollama", case["source_id"]))
        return {"status": "blocked" if case["source_id"] == "qa-002" else "rejected"}

    with pytest.raises(RuntimeError, match="interruption"):
        paired.run({"deepseek": first, "ollama": second})
    mid = paired.summary()
    assert mid["providers"]["deepseek"]["recorded"] == 1
    assert mid["providers"]["ollama"]["recorded"] == 1
    summary = paired.run({"deepseek": first, "ollama": second})
    assert calls.count(("deepseek", "qa-000")) == 1
    assert calls.count(("ollama", "qa-000")) == 1
    assert summary["providers"]["deepseek"]["objective_valid"] == 100
    assert summary["providers"]["ollama"]["blocked"] == 1
    assert summary["providers"]["ollama"]["rejected"] == 99
    assert summary["providers"]["ollama"]["denominator"] == 100


def test_budget_exhausted_is_blocked_without_inventing_attempt_usage():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE teacher_attempts (id INTEGER PRIMARY KEY, task_id TEXT, "
                       "latency_ms REAL, usage_json TEXT, estimated_cost_usd REAL)")

    class Store:
        pass

    class Pipeline:
        def __init__(self, errors):
            self.errors = errors

        def run(self, source_id, source_version):
            assert (source_id, source_version) == ("qa-source", 1)
            return {"task_id": "qa-task", "status": "failed", "errors": self.errors}

    store = Store()
    store.connection = connection
    case = {"source_id": "qa-source", "source_version": 1}
    blocked = _executor(store, Pipeline(["budget_exhausted"]))(case)
    rejected = _executor(store, Pipeline(["validation_failed"]))(case)
    assert blocked == {"status": "blocked", "task_id": "qa-task",
                       "reason": "budget_exhausted", "latency_ms": 0,
                       "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0}
    assert rejected["status"] == "rejected"
    connection.close()


def test_prepare_rejects_self_consistent_but_invalid_calibration_proof(tmp_path):
    plan_path, proof, clean, _ = _fixture(tmp_path)
    proof.write_text('{"format_version":"not-a-t06-proof","signed":true}\n')
    plan = json.loads(plan_path.read_text())
    plan["proof_sha256"] = _sha(proof)
    plan_path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="proof|calibration"):
        load_pinned_plan(plan_path, proof, clean)


def test_resume_rejects_status_and_cost_rewrite_with_same_case_key(tmp_path):
    paired = _run(tmp_path)
    paired.run({"deepseek": lambda _: {"status": "rejected", "estimated_cost_usd": 0.01},
                "ollama": lambda _: {"status": "blocked"}})
    path = paired.root / "outcomes/000-deepseek.json"
    outcome = json.loads(path.read_text())
    outcome["status"] = "candidate"
    outcome["estimated_cost_usd"] = 999999
    path.write_text(json.dumps(outcome))
    with pytest.raises(ValueError, match="outcome|integrity|metric"):
        paired.summary()


def test_structural_proof_does_not_pass_actual_signoff_replay(tmp_path):
    plan_path, proof, clean, _ = _fixture(tmp_path)
    plan = load_pinned_plan(plan_path, proof, clean)
    store = DataStore(tmp_path / "qa.sqlite")
    try:
        with pytest.raises(ValueError, match="calibration proof"):
            verify_calibrated_cases(store, plan, proof)
    finally:
        store.close()


def test_interrupted_export_recovers_sqlite_row_without_second_provider_call(
        tmp_path, monkeypatch):
    paired = _run(tmp_path)
    from recipe_distillation import paired_experiment

    original_write = paired_experiment._atomic_json
    calls = []
    interrupted = False

    def fail_after_row(path, value):
        nonlocal interrupted
        if path.name == "000-deepseek.json" and not interrupted:
            interrupted = True
            raise OSError("offline export interruption")
        original_write(path, value)

    monkeypatch.setattr(paired_experiment, "_atomic_json", fail_after_row)

    def deepseek(case):
        calls.append(case["source_id"])
        return {"status": "rejected", "estimated_cost_usd": 0.01}

    with pytest.raises(OSError, match="export interruption"):
        paired.run({"deepseek": deepseek, "ollama": lambda _: {"status": "blocked"}})
    assert calls == ["qa-000"]
    assert not (paired.root / "outcomes/000-deepseek.json").exists()
    summary = paired.run({"deepseek": deepseek,
                          "ollama": lambda _: {"status": "blocked"}})
    assert calls.count("qa-000") == 1
    assert (paired.root / "outcomes/000-deepseek.json").is_file()
    assert summary["providers"]["deepseek"]["recorded"] == 100


def test_local_first_resume_shares_manifest_and_preserves_both_accounting(tmp_path):
    paired = _run(tmp_path)
    calls = {"deepseek": 0, "ollama": 0}

    def local(case):
        calls["ollama"] += 1
        return {"status": "candidate" if case["source_id"] != "qa-003" else "blocked",
                "input_tokens": 4, "output_tokens": 2, "estimated_cost_usd": 0}

    first = paired.run({"ollama": local})
    original_manifest = (paired.root / "manifest.json").read_bytes()
    assert first["providers"]["ollama"]["recorded"] == 100
    assert first["providers"]["ollama"]["blocked"] == 1
    assert first["providers"]["deepseek"]["pending"] == 100
    assert first["providers"]["ollama"]["input_tokens"] == 400
    assert paired.run({"ollama": local}) == first
    assert calls["ollama"] == 100

    def paid(_case):
        calls["deepseek"] += 1
        return {"status": "rejected", "estimated_cost_usd": 0.001}

    second = paired.run({"deepseek": paid})
    assert (paired.root / "manifest.json").read_bytes() == original_manifest
    assert calls == {"deepseek": 100, "ollama": 100}
    assert second["providers"]["deepseek"]["rejected"] == 100
    assert second["providers"]["deepseek"]["estimated_cost_usd"] == 0.1
    assert second["providers"]["ollama"] == first["providers"]["ollama"]
    outcome = paired.root / "outcomes/000-ollama.json"
    data = json.loads(outcome.read_text())
    data["input_tokens"] = 999999
    outcome.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="outcome differs"):
        paired.run({"deepseek": lambda _: pytest.fail("must check both legs first")})


def test_cli_local_never_reads_paid_key_and_paid_leg_requires_opt_in(tmp_path, monkeypatch):
    plan_path, proof, clean, providers = _fixture(tmp_path)
    plan = load_pinned_plan(plan_path, proof, clean)
    proof_sha = _sha(proof)
    pins = {name: {**spec, "calibration_proof_sha256": proof_sha,
                   "t19_state_path": str(tmp_path / f"{name}-state.json")}
            for name, spec in providers.items()}
    budget_plan = {"max_calls": 100, "max_usd": "10", "max_training_seconds": "1",
                   "price_usd": "0.01"}
    full = {name: (SimpleNamespace(provider=name), budget_plan, proof,
                   tmp_path / f"{name}-state.json") for name in providers}
    monkeypatch.setattr(runner_script, "load_pinned_plan", lambda *_: plan)
    monkeypatch.setattr(runner_script, "_specs", lambda *_: (pins, full))
    monkeypatch.setattr(runner_script, "verify_database_cases", lambda *_: None)
    monkeypatch.setattr(runner_script, "verify_calibrated_cases", lambda *_: None)
    monkeypatch.setattr(runner_script, "PersistentBudget", lambda *_args, **_kwargs: object())
    created = []

    class OfflineClient:
        def __init__(self, config, api_key=None):
            assert config.provider == "ollama" and api_key is None
            created.append(config.provider)

        def close(self):
            pass

    class NoPaidKey(dict):
        def get(self, key, default=None):
            if key == "COOK_DEEPSEEK_API_KEY":
                pytest.fail("local leg read paid credential")
            return super().get(key, default)

    monkeypatch.setattr(runner_script, "TeacherClient", OfflineClient)
    monkeypatch.setattr(runner_script, "TeacherPipeline", lambda *_args: object())
    monkeypatch.setattr(runner_script, "_executor", lambda *_args: lambda _: {
        "status": "blocked", "reason": "offline QA", "estimated_cost_usd": 0})
    monkeypatch.setattr(runner_script.os, "environ", NoPaidKey())
    args = ["run_paired_teachers.py", "--plan", str(plan_path), "--proof", str(proof),
            "--clean", str(clean), "--database", str(tmp_path / "db.sqlite"),
            "--provider-specs", str(tmp_path / "specs.json"),
            "--output", str(tmp_path / "run"), "--execute"]
    monkeypatch.setattr(sys, "argv", args + ["--provider", "ollama"])
    assert runner_script.main() == 0
    assert created == ["ollama"]
    summary = json.loads((tmp_path / "run/summary.json").read_text())
    assert summary["providers"]["ollama"]["recorded"] == 100
    assert summary["providers"]["deepseek"]["pending"] == 100
    monkeypatch.setattr(sys, "argv", args + ["--provider", "deepseek"])
    with pytest.raises(SystemExit) as error:
        runner_script.main()
    assert error.value.code == 2
    assert created == ["ollama"]
