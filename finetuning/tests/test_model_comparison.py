"""Self-authored T23 pairing checks; no model or real Gold quality comparison."""

import copy
import json
import shutil
from pathlib import Path

import pytest

import recipe_distillation.metrics_provenance as provenance
import recipe_distillation.model_comparison as comparison
from recipe_distillation.evaluation import evaluate_one
from recipe_distillation.model_comparison import _case_ids, compare_frozen, compare_rows

PAIR = json.loads((Path(__file__).resolve().parents[1] / "examples/t07_pair.json").read_text())


class ByteTokenizer:
    def apply_chat_template(self, chat, **_kwargs):
        return list("".join(item["content"] for item in chat).encode())

    def __call__(self, text, **_kwargs):
        return {"input_ids": list(text.encode())}


class EncodingTokenizer(ByteTokenizer):
    def apply_chat_template(self, chat, **kwargs):
        return {"input_ids": super().apply_chat_template(chat, **kwargs)}


def gold(source_id):
    return {"request_sha256": "a" * 64,
            "request": {"mode": "extract_text", "text": PAIR["source_text"]},
            "source": {"source_id": source_id, "source_version": 1},
            "strata": ["normal"], "challenge_tags": [],
            "final": {"kind": "recipe", "route": "direct", "expected_status": "success",
                      "output": PAIR["direct"], "metrics": {"ingredient_entities": [],
                          "quantity_units": [], "durations": [], "critical_edges": []}}}


def test_same_request_different_real_sources_keep_two_paired_case_denominators():
    gold_rows = [gold("source-one"), gold("source-two")]
    assert len(set(_case_ids(gold_rows))) == 2
    runs = {}
    for model in ("strict_0_6b", "comparison_0_8b"):
        runs[model] = {}
        for route in ("direct", "layered"):
            runs[model][route] = [evaluate_one(item, PAIR["source_text"], route,
                lambda _chat, selected_route, _case: {"content": json.dumps(
                    PAIR[selected_route], ensure_ascii=False)}, input_policy="request_only_base")
                for item in gold_rows]
    profiles = {"strict_0_6b": {"max_prompt_tokens": 99999,
                                 "template_enable_thinking_false": True},
                "comparison_0_8b": {"max_prompt_tokens": 99999,
                                      "template_enable_thinking_false": False}}
    tokenizers = {"strict_0_6b": ByteTokenizer(), "comparison_0_8b": EncodingTokenizer()}
    report = compare_rows(gold_rows, runs, tokenizers, profiles, dataset_version="self-authored")
    assert report["case_count"] == 2 and report["paired_case_routes"] == 4
    assert report["length_buckets"]["both_fit"] == 4
    assert report["winner"] is None
    assert report["output_truncation"]["strict_0_6b"]["unknown"] == 4
    assert all(item["models"]["strict_0_6b"]["prompt_tokens_local"] > 0
               for item in report["cases"])
    assert all(item["models"]["strict_0_6b"]["output_tokens_local"] > 0
               for item in report["cases"])
    overlong = copy.deepcopy(profiles)
    overlong["comparison_0_8b"]["max_prompt_tokens"] = 1
    length_report = compare_rows(gold_rows, runs, tokenizers, overlong,
                                 dataset_version="self-authored")
    assert length_report["length_buckets"]["strict_0_6b_only"] == 4
    changed = copy.deepcopy(runs)
    changed["comparison_0_8b"]["direct"][1]["request_id"] = changed[
        "comparison_0_8b"]["direct"][0]["request_id"]
    with pytest.raises(ValueError, match="frozen Gold"):
        compare_rows(gold_rows, changed, tokenizers, profiles, dataset_version="self-authored")
    changed = copy.deepcopy(runs)
    changed["strict_0_6b"]["direct"][0]["finish_reason"] = "length"
    marked = compare_rows(gold_rows, changed, tokenizers, profiles,
                          dataset_version="self-authored")
    assert marked["paired_case_routes"] == 4
    assert marked["cases"][0]["models"]["strict_0_6b"]["finish_reason"] == "length"
    assert marked["cases"][0]["models"]["strict_0_6b"]["output_truncated"] is True
    assert marked["output_truncation"]["strict_0_6b"]["truncated"] == 1


@pytest.mark.parametrize("path", [
    "finetuning/src/recipe_distillation/split_pack.py",
    "finetuning/prompts/t11-system-v2.txt",
    "backend/cook_scheduler/engine.py",
])
def test_rule_fingerprint_tracks_prompt_normalizer_and_scheduler(tmp_path, monkeypatch, path):
    before = provenance.rules_provenance()
    for name in before["files"]:
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(provenance.ROOT / name, destination)
    monkeypatch.setattr(provenance, "ROOT", tmp_path)
    assert provenance.rules_provenance() == before
    target = tmp_path / path
    target.write_bytes(target.read_bytes() + b"\nfixture change")
    assert provenance.rules_provenance()["sha256"] != before["sha256"]


def test_unverified_qwen35_profile_blocks_before_transformers_or_model_call(tmp_path, monkeypatch):
    monkeypatch.setattr(comparison, "_gold_snapshot", lambda _: ([], [], {"version": "fixture"},
                                                            "f" * 64))
    root = Path(__file__).resolve().parents[1]
    profiles = {"strict_0_6b": json.loads((root / "configs/t23-qwen3-0.6b-profile.json").read_text()),
                "comparison_0_8b": json.loads((root / "configs/t23-qwen3.5-0.8b-profile.json").read_text())}
    profiles["comparison_0_8b"]["compatibility_status"] = "unverified_fixture"
    inputs = {model: tmp_path for model in profiles}
    with pytest.raises(ValueError, match="comparison_0_8b.*unverified"):
        compare_frozen(tmp_path, inputs, profiles, inputs, inputs, tmp_path / "smoke.json")
    assert not list(tmp_path.iterdir())


def test_comparison_requires_matching_text_only_engineering_smoke(tmp_path, monkeypatch):
    monkeypatch.setattr(comparison, "_gold_snapshot", lambda _: ([], [], {"version": "fixture"},
                                                            "f" * 64))
    root = Path(__file__).resolve().parents[1]
    profiles = {"strict_0_6b": json.loads((root / "configs/t23-qwen3-0.6b-profile.json").read_text()),
                "comparison_0_8b": json.loads((root / "configs/t23-qwen3.5-0.8b-profile.json").read_text())}
    profiles["comparison_0_8b"]["profile_file_sha256"] = "f" * 64
    smoke = tmp_path / "smoke.json"
    smoke.write_text(json.dumps({"status": "ENGINEERING_SMOKE_ONLY_NOT_GOLD_QUALITY",
                                 "model": "Qwen/Qwen3.5-0.8B", "revision": profiles[
                                     "comparison_0_8b"]["revision"],
                                 "text_class": "Qwen3_5ForCausalLM",
                                 "vision_component_loaded": True,
                                 "missing_weight_keys": 0, "unexpected_weight_keys": 0,
                                 "transformers": "5.3.0", "profile_sha256": "f" * 64}))
    inputs = {model: tmp_path for model in profiles}
    with pytest.raises(ValueError, match="compatibility smoke"):
        compare_frozen(tmp_path, inputs, profiles, inputs, inputs, smoke)
