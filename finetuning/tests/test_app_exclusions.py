import json

import pytest

from recipe_distillation import app_exclusions as app


def test_transitive_same_name_parent_and_material_groups_are_order_independent():
    members = {"one": {"name:饭", "family:fish"}, "two": {"name:饭", "receipt:two"},
               "three": {"receipt:two", "family:soup"}, "four": {"family:soup"},
               "five": {"family:toast"}}
    groups = app._components(members)
    assert groups == app._components(dict(reversed(list(members.items()))))
    assert sorted(len(group["receipts"]) for group in groups) == [1, 4]


def test_source_keys_use_signed_families_hashes_and_normalized_title():
    row = {"source_id": "s", "family_id": "family", "raw_hash": "raw", "clean_hash": "clean",
           "normalized_hash": "norm", "clean_text": "# Ａ 饭的做法"}
    binding = {"source": {"source_id": "s", "version": 1},
               "raw_source_sha256": "raw", "clean_source_sha256": "clean"}
    assert app._source_keys(binding, {("s", 1): row}) == {
        "source:s", "family:family", "content:raw", "content:clean", "normalized:norm", "name:a饭"}
    with pytest.raises(ValueError, match="differs"):
        app._source_keys({**binding, "raw_source_sha256": "altered"}, {("s", 1): row})


def test_controlled_excluded_and_parent_evidence_required(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "_signed_rows", lambda proof: {})
    monkeypatch.setattr(app, "revalidate_search_completion", lambda *a, **kw: {
        "receipt_sha256": "control", "status": "CONTROLLED_BASELINE_ONLY"})
    receipt = tmp_path / "receipt"
    receipt.write_text(json.dumps({"request_kind": "search_followup",
                                   "search_link": {"material_mode": "controlled_signed_material"}}))
    inputs = tmp_path / "inputs"
    spec = {"receipt": "receipt", "budget_state": "budget"}
    inputs.write_text(json.dumps([spec]))
    with pytest.raises(ValueError, match="chain"):
        app.exclusion_manifest(inputs, receipt, receipt)
    spec.update(initial_receipt="receipt", initial_budget_state="first")
    inputs.write_text(json.dumps([spec]))
    result = app.exclusion_manifest(inputs, receipt, receipt)
    assert result["components"] == [] and result["controlled_excluded"] == ["control"]
    assert not result["training_eligible"] and not result["gold_eligible"]
