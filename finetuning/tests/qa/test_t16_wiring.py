"""Independent, self-authored control-flow checks for T16 producer wiring."""

import copy
import json
from pathlib import Path

import pytest

from recipe_distillation import ablation_execution
from recipe_distillation.ablation import VERSION, freeze_validation
from recipe_distillation.evaluation import BaselineConfig
from recipe_distillation.rag_routing import RoutingConfig


def test_final_rejects_changed_model_revision_before_gold_or_runner(tmp_path, monkeypatch):
    frozen_binding = {"dataset_role": "validation", "dataset_sha256": "validation-only",
                      "base_model_revision": "frozen-revision"}
    validation = {"version": VERSION, "stage": "validation", "status": "REVIEW_REQUIRED",
                  "dataset_sha256": "validation-only", "paired": [{"case_id": "val-only"}],
                  "runs": {"base": {"manifest_sha256": "validation-arm",
                                    "binding": frozen_binding}}}
    report_path = tmp_path / "validation.json"
    report_path.write_text(json.dumps(validation))
    freeze_path = tmp_path / "freeze.json"
    freeze_path.write_text(json.dumps(freeze_validation(validation, "base", "fixture choice")))

    def must_not_open_gold(_path):
        raise AssertionError("Gold was opened before frozen model revision was checked")

    monkeypatch.setattr(ablation_execution, "_gold_snapshot", must_not_open_gold)
    with pytest.raises(ValueError, match="configuration|revision"):
        ablation_execution.run_paired_ablation(
            stage="final", database=tmp_path / "database.sqlite", pack_dirs=None,
            review_files=None, gold_dir=tmp_path / "gold", index_dir=tmp_path / "index",
            catalog=tmp_path / "catalog", tokenizer_dir=tmp_path / "tokenizer",
            environment=tmp_path / "environment", baseline=BaselineConfig(
                model="Qwen/Qwen3-0.6B", model_revision="changed-revision", seed=1,
                endpoint="http://127.0.0.1:8000/v1"), routing=RoutingConfig(),
            runner_factory=lambda *_: pytest.fail("runner loaded"), variant="base",
            output_root=tmp_path / "runs", version="final", validation_report=report_path,
            validation_freeze=freeze_path)


def test_validation_pair_rejects_same_case_with_different_reviewed_answer(monkeypatch):
    reviewed = {"request_sha256": "a" * 64, "source": None,
                "request": {"mode": "retrieve_by_name", "dish_name": "自编菜"},
                "strata": ["insufficient"], "challenge_tags": [],
                "final": {"kind": "non_success", "expected_status": "insufficient_information",
                          "expected_error_code": "source_not_found", "output": None,
                          "metrics": {name: [] for name in (
                              "ingredient_entities", "quantity_units", "durations",
                              "critical_edges", "continuous_groups")}}}
    rewritten = copy.deepcopy(reviewed)
    rewritten["final"]["output"] = {"status": "different reviewed answer"}
    pins = {"gold_exclusion_manifest_sha256": "same-gold-exclusion"}

    def snapshot(_pack, _reviews, *, expected_route):
        return ([reviewed] if expected_route == "direct" else [rewritten],
                [None], pins)

    monkeypatch.setattr(ablation_execution, "validation_snapshot", snapshot)
    with pytest.raises(ValueError, match="validation sources or labels differ"):
        ablation_execution.validation_pair({"direct": None, "layered": None},
                                          {"direct": None, "layered": None})


@pytest.mark.parametrize("group", ("base", "base_rag", "finetuned", "finetuned_rag"))
def test_final_preflight_checks_every_arm_not_only_selected_one(tmp_path, group):
    from test_ablation_execution import _frozen_static_fixture

    report, freeze, gold, config, profile = _frozen_static_fixture(tmp_path)
    report["runs"][group]["binding"]["base_model_revision"] = "changed-after-validation"
    with pytest.raises(ValueError, match="frozen candidate|model, profile, decoding"):
        ablation_execution._final_static_preflight(
            report, freeze, gold, config, profile, "index-hash", "base", None)


def test_final_preflight_rejects_validation_gold_case_intersection(tmp_path):
    from test_ablation_execution import _frozen_static_fixture

    report, freeze, _gold, config, profile = _frozen_static_fixture(tmp_path)
    overlap = [{"request_sha256": "a" * 64, "source": None}]
    with pytest.raises(ValueError, match="overlaps frozen Gold"):
        ablation_execution._final_static_preflight(
            report, freeze, overlap, config, profile, "index-hash", "base", None)


def test_validation_pair_rejects_different_canonical_recipe_truth(monkeypatch):
    pair = json.loads((Path(__file__).resolve().parents[2] /
                       "examples/t07_pair.json").read_text())
    metrics = {name: [] for name in ("ingredient_entities", "quantity_units", "durations",
                                      "critical_edges", "continuous_groups")}

    def snapshot(_pack, _reviews, *, expected_route):
        record = {"request_sha256": "a" * 64, "source": None,
                  "request": {"mode": "extract_text", "text": pair["source_text"]},
                  "strata": ["normal"], "challenge_tags": [],
                  "final": {"kind": "recipe", "route": expected_route,
                            "expected_status": "success", "expected_error_code": None,
                            "metrics": metrics, "output": pair[expected_route]}}
        return [record], [pair["source_text"]], {
            "gold_exclusion_manifest_sha256": "self-authored-exclusion"}

    monkeypatch.setattr(ablation_execution, "validation_snapshot", snapshot)
    packs = {"direct": None, "layered": None}
    assert ablation_execution.validation_pair(packs, packs)[2]["case_count"] == 1
    original = ablation_execution.convert_layered

    def changed_reviewed_truth(source_text, output):
        recipe = original(source_text, output)
        return recipe.model_copy(update={"name": recipe.name + "（另一道菜）"})

    monkeypatch.setattr(ablation_execution, "convert_layered", changed_reviewed_truth)
    with pytest.raises(ValueError, match="reviewed recipe truths differ"):
        ablation_execution.validation_pair(packs, packs)
