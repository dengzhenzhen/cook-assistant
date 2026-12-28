"""Build a self-authored T03 format fixture; never use it as training data."""

from pathlib import Path

from recipe_distillation.data_store import DataStore, SourceInput, verify_snapshot

ROOT = Path("finetuning")
store = DataStore(ROOT / "cache" / "t03-synthetic.sqlite")
source = SourceInput(
    source_id="synthetic-rice-v1",
    family_id="synthetic-rice-family",
    url="https://example.invalid/self-authored-rice",
    fetched_at="2026-11-18T00:00:00Z",
    license_basis="Self-authored synthetic example; no third-party recipe",
    raw_text="合成示例：米1杯，加水1杯，煮10分钟。",
)
version, _ = store.import_source(source)
task = store.create_task(source.source_id, version, "extract_text", "synthetic-pipeline-v1")
store.claim_stage(task, "clean")
store.complete_stage(task, "clean", {"text": source.raw_text})
store.claim_stage(task, "labeled")
store.complete_stage(task, "labeled", {
    "label": {"ingredients": [{"name": "米", "quantity": "1杯"}], "duration_seconds": 600},
    "teacher_model": "synthetic-manual-fixture", "prompt_version": "none-fixture-v1",
    "evidence": [
        {"field_path": "ingredients[0].quantity", "quote": "米1杯"},
        {"field_path": "duration_seconds", "quote": "煮10分钟"},
    ],
    "estimated_fields": [],
})
store.claim_stage(task, "reviewed")
store.complete_stage(task, "reviewed", {
    "reviewer_id": "synthetic-fixture-author", "decision": "approved",
    "reviewed_at": "2026-11-18T00:00:00Z",
})
store.claim_stage(task, "splits")
store.complete_stage(task, "splits", {"split": "train"})
path = store.export_snapshot(
    ROOT / "examples" / "t03_synthetic", "sample-v1",
    {"synthetic": True, "training_eligible": False, "purpose": "format-fixture-only"},
)
verify_snapshot(path)
store.close()
print(path)
