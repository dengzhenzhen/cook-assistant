import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from finetuning.scripts import run_paired_teachers as runner_script

from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput
from recipe_distillation.paired_experiment import (
    PairedRun,
    load_pinned_plan,
    verify_calibrated_cases,
    verify_database_cases,
)


def fixtures(tmp_path):
    proof = tmp_path / "proof.json"
    proof.write_text(json.dumps({"format_version": "t06-human-calibration-1",
                                 "calibration": {}, "t06_manifest_sha256": "a" * 64}) + "\n")
    clean = tmp_path / "clean.jsonl"
    cases, rows = [], []
    for index in range(100):
        source_id = f"source-{index:03d}"
        text = f"完整菜谱原文 {index}"
        row = {"source_id": source_id, "source_version": 1,
               "family_id": f"family-{index:03d}", "task_id": f"task-{index:03d}",
               "raw_hash": hashlib.sha256(text.encode()).hexdigest(),
               "clean_hash": hashlib.sha256(text.encode()).hexdigest(),
               "clean_text": text}
        rows.append(row)
        cases.append({key: row[key] for key in (
            "source_id", "source_version", "family_id", "task_id", "raw_hash", "clean_hash"
        )} | {"sampling_stratum": "test_stratum"})
    clean.write_text("".join(json.dumps(row) + "\n" for row in rows))
    plan = {"format": "t08-pair-input-plan-1", "status": "PREPARED_NOT_RUN",
            "proof_sha256": hashlib.sha256(proof.read_bytes()).hexdigest(),
            "clean_sha256": hashlib.sha256(clean.read_bytes()).hexdigest(),
            "cases": cases}
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    return path, proof, clean


def run(tmp_path):
    plan_path, proof, clean = fixtures(tmp_path)
    plan = load_pinned_plan(plan_path, proof, clean)
    providers = {name: {"provider": name, "config_sha256": "a" * 64,
                        "t19_plan_sha256": ("b" if name == "deepseek" else "c") * 64}
                 for name in ("deepseek", "local")}
    return PairedRun(tmp_path / "out", plan, hashlib.sha256(plan_path.read_bytes()).hexdigest(),
                     providers)


def test_hash_pinned_plan_rejects_changed_clean_and_duplicate_case(tmp_path):
    plan_path, proof, clean = fixtures(tmp_path)
    assert len(load_pinned_plan(plan_path, proof, clean)["cases"]) == 100
    clean.write_text(clean.read_text() + "extra\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        load_pinned_plan(plan_path, proof, clean)


def test_self_consistent_fake_signoff_is_rejected_before_run(tmp_path):
    plan_path, proof, clean = fixtures(tmp_path)
    proof.write_text('{"format_version":"not-a-t06-proof","signed":true}\n')
    plan = json.loads(plan_path.read_text())
    plan["proof_sha256"] = hashlib.sha256(proof.read_bytes()).hexdigest()
    plan_path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="human calibration proof"):
        load_pinned_plan(plan_path, proof, clean)


def test_calibration_must_cover_every_planned_case(tmp_path, monkeypatch):
    paired = run(tmp_path)
    allowed = {(case["source_id"], case["source_version"], case["clean_hash"])
               for case in paired.plan["cases"][:-1]}
    monkeypatch.setattr("recipe_distillation.paired_experiment._calibration_sources",
                        lambda _proof, _store: allowed)
    with pytest.raises(ValueError, match="absent from calibrated"):
        verify_calibrated_cases(object(), paired.plan, tmp_path / "proof.json")


def test_database_preflight_checks_teacher_selected_clean_stage(tmp_path):
    store = DataStore(tmp_path / "sources.sqlite")
    raw = "完整原文以及食材和步骤"
    source = SourceInput(source_id="one", family_id="one", url="https://example.org/one",
                         fetched_at=datetime.now(timezone.utc), license_basis="self-authored",
                         raw_text=raw)
    version, _ = store.import_source(source)
    tasks = [store.create_task("one", version, TaskMode.RETRIEVE_BY_NAME, name)
             for name in ("t05-first", "t05-second")]
    selected, other = sorted(tasks)
    for task, text in ((selected, "不同的清洗正文"), (other, raw)):
        assert store.claim_stage(task, "clean")
        store.complete_stage(task, "clean", {"text": text})
    case = {"source_id": "one", "source_version": version, "task_id": other,
            "raw_hash": hashlib.sha256(raw.encode()).hexdigest(),
            "clean_hash": hashlib.sha256(raw.encode()).hexdigest()}
    try:
        with pytest.raises(ValueError, match="TeacherPipeline-selected"):
            verify_database_cases(store, {"cases": [case]})
    finally:
        store.close()


def test_atomic_resume_keeps_rejections_in_both_denominators(tmp_path):
    paired = run(tmp_path)
    prepared = paired.prepare()
    assert all(item["pending"] == 100 for item in prepared["providers"].values())
    calls = []
    interrupted = False

    def deepseek(case):
        nonlocal interrupted
        calls.append(("deepseek", case["source_id"]))
        if case["source_id"] == "source-001" and not interrupted:
            interrupted = True
            raise KeyboardInterrupt
        return {"status": "candidate", "latency_ms": 12,
                "input_tokens": 10, "output_tokens": 5, "estimated_cost_usd": 0.001}

    def local(case):
        calls.append(("local", case["source_id"]))
        return {"status": "rejected" if case["source_id"] == "source-004" else "candidate",
                "latency_ms": 20, "input_tokens": 8, "output_tokens": 4,
                "estimated_cost_usd": 0}

    with pytest.raises(KeyboardInterrupt):
        paired.run({"deepseek": deepseek, "local": local})
    assert (paired.root / "outcomes/000-deepseek.json").is_file()
    assert (paired.root / "outcomes/000-local.json").is_file()
    summary = paired.run({"deepseek": deepseek, "local": local})
    assert calls.count(("deepseek", "source-000")) == 1
    assert calls.count(("local", "source-000")) == 1
    assert summary["providers"]["deepseek"]["denominator"] == 100
    assert summary["providers"]["deepseek"]["objective_valid"] == 100
    assert summary["providers"]["local"]["objective_valid"] == 99
    assert summary["providers"]["local"]["rejected"] == 1
    assert summary["providers"]["local"]["recorded"] == 100
    assert summary["human_field_adjudication"] == "PENDING"
    assert summary["teacher_choice"] == "UNDECIDED"
    assert paired.run({"deepseek": deepseek, "local": local}) == summary
    assert len(calls) == 201


def test_local_leg_can_run_first_with_other_provider_pending(tmp_path):
    paired = run(tmp_path)
    calls = {"local": 0, "deepseek": 0}

    def local(_case):
        calls["local"] += 1
        return {"status": "candidate", "latency_ms": 4}

    def deepseek(_case):
        calls["deepseek"] += 1
        return {"status": "rejected", "latency_ms": 6}

    first = paired.run({"local": local})
    assert first["providers"]["local"]["recorded"] == 100
    assert first["providers"]["deepseek"]["pending"] == 100
    assert calls == {"local": 100, "deepseek": 0}
    assert paired.run({"local": local}) == first
    assert calls["local"] == 100
    final = paired.run({"deepseek": deepseek})
    assert final["providers"]["deepseek"]["rejected"] == 100
    assert final["providers"]["local"]["objective_valid"] == 100
    assert calls == {"local": 100, "deepseek": 100}


def test_unselected_leg_tamper_blocks_resume_before_calls(tmp_path):
    paired = run(tmp_path)
    paired.run({"local": lambda _: {"status": "candidate", "estimated_cost_usd": 0}})
    path = paired.root / "outcomes/000-local.json"
    row = json.loads(path.read_text())
    row["status"] = "rejected"
    path.write_text(json.dumps(row))
    invoked = 0

    def deepseek(_case):
        nonlocal invoked
        invoked += 1
        return {"status": "candidate"}

    with pytest.raises(ValueError, match="outcome differs"):
        paired.run({"deepseek": deepseek})
    assert invoked == 0


def test_cli_ollama_only_skips_paid_key_and_deepseek_client(tmp_path, monkeypatch):
    plan_path, proof, clean = fixtures(tmp_path)
    plan = load_pinned_plan(plan_path, proof, clean)
    proof_sha = hashlib.sha256(proof.read_bytes()).hexdigest()
    pins = {name: {"provider": name, "config_sha256": "a" * 64,
                   "t19_plan_sha256": "b" * 64, "calibration_proof_sha256": proof_sha,
                   "t19_state_path": str(tmp_path / f"{name}-budget.json")}
            for name in ("deepseek", "ollama")}
    budget_plan = {"max_calls": 100, "max_usd": "10", "max_training_seconds": "1",
                   "price_usd": "0.01"}
    full = {name: (SimpleNamespace(provider=name), budget_plan, proof,
                   tmp_path / f"{name}-budget.json") for name in pins}
    monkeypatch.setattr(runner_script, "load_pinned_plan", lambda *_: plan)
    monkeypatch.setattr(runner_script, "_specs", lambda *_: (pins, full))
    monkeypatch.setattr(runner_script, "verify_database_cases", lambda *_: None)
    monkeypatch.setattr(runner_script, "verify_calibrated_cases", lambda *_: None)
    monkeypatch.setattr(runner_script, "PersistentBudget", lambda *_args, **_kwargs: object())
    created = []

    class Client:
        def __init__(self, config, api_key=None):
            created.append((config.provider, api_key))

        def close(self):
            pass

    class Environment(dict):
        def get(self, key, default=None):
            if key == "COOK_DEEPSEEK_API_KEY":
                raise AssertionError("Ollama leg read the DeepSeek key")
            return super().get(key, default)

    monkeypatch.setattr(runner_script, "TeacherClient", Client)
    monkeypatch.setattr(runner_script, "TeacherPipeline", lambda *_args: object())
    monkeypatch.setattr(runner_script, "_executor", lambda *_args: lambda _: {
        "status": "candidate", "input_tokens": 0, "output_tokens": 0,
        "estimated_cost_usd": 0,
    })
    monkeypatch.setattr(runner_script.os, "environ", Environment())
    output = tmp_path / "cli-run"
    monkeypatch.setattr(sys, "argv", ["run_paired_teachers.py", "--plan", str(plan_path),
                                   "--proof", str(proof), "--clean", str(clean),
                                   "--database", str(tmp_path / "db.sqlite"),
                                   "--provider-specs", str(tmp_path / "specs.json"),
                                   "--output", str(output), "--execute", "--provider", "ollama"])
    assert runner_script.main() == 0
    assert created == [("ollama", None)]
    summary = json.loads((output / "summary.json").read_text())
    assert summary["providers"]["ollama"]["recorded"] == 100
    assert summary["providers"]["deepseek"]["pending"] == 100


def test_resume_rejects_tampered_outcome_or_changed_provider_budget(tmp_path):
    paired = run(tmp_path)
    paired.run({"deepseek": lambda _: {"status": "blocked"},
                "local": lambda _: {"status": "blocked"}})
    outcome = paired.root / "outcomes/000-deepseek.json"
    data = json.loads(outcome.read_text())
    data["status"] = "candidate"
    data["estimated_cost_usd"] = 999999
    outcome.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="outcome differs"):
        paired.run({"deepseek": lambda _: {"status": "blocked"},
                    "local": lambda _: {"status": "blocked"}})
    changed = dict(paired.providers)
    changed["deepseek"] = {**changed["deepseek"], "t19_plan_sha256": "d" * 64}
    other = PairedRun(paired.root, paired.plan, paired.manifest["plan_sha256"], changed)
    with pytest.raises(ValueError, match="manifest changed"):
        other.prepare()


def test_missing_export_is_regenerated_from_authoritative_sqlite(tmp_path):
    paired = run(tmp_path)
    summary = paired.run({"deepseek": lambda _: {"status": "rejected", "estimated_cost_usd": 0.01},
                          "local": lambda _: {"status": "blocked"}})
    path = paired.root / "outcomes/000-deepseek.json"
    original = path.read_bytes()
    path.unlink()
    assert paired.summary() == summary
    assert path.read_bytes() == original


def test_sqlite_row_hash_detects_accidental_ledger_corruption(tmp_path):
    paired = run(tmp_path)
    paired.run({"deepseek": lambda _: {"status": "rejected"},
                "local": lambda _: {"status": "blocked"}})
    db = sqlite3.connect(paired.root / "outcomes.sqlite")
    with db:
        db.execute("UPDATE paired_outcomes SET payload_json='{}' "
                   "WHERE case_index=0 AND provider='deepseek'")
    db.close()
    with pytest.raises(ValueError, match="row hash mismatch"):
        paired.summary()


def test_infrastructure_error_leaves_case_pending(tmp_path):
    paired = run(tmp_path)

    def unavailable(_):
        raise RuntimeError("offline infrastructure unavailable")

    with pytest.raises(RuntimeError, match="infrastructure unavailable"):
        paired.run({"deepseek": unavailable, "local": lambda _: {"status": "candidate"}})
    assert paired.summary()["providers"]["deepseek"]["pending"] == 100
    assert not (paired.root / "outcomes/000-deepseek.json").exists()
