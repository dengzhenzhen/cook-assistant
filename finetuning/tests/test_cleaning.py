import hashlib
import json
from datetime import datetime, timezone

import pytest

from recipe_distillation.cleaning import (
    CleanRecord,
    clean_text,
    cluster,
    normalized_hash,
    quarantine_reason,
    review_queue,
    run_cleaning,
)
from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput

RAW = (
    "# 番茄炒蛋\n\n## 必备原料和工具\n- 鸡蛋 2 个\n- 番茄 3 个\n"
    "## 操作\n1. 先切番茄，花费 2 分钟。\n2. 鸡蛋放入锅中翻炒 3 分钟。\n"
    "3. 加入番茄翻炒，再煮 5 分钟，盛出。\n"
    "![成品](./dish.jpg)\n"
    "如果您遵循本指南的制作流程而发现有问题或可以改进的流程，请提出 Issue 或 Pull request 。\n"
)


def record(source_id, text, original_family=None):
    return CleanRecord(source_id, source_id, 1, original_family or source_id,
                       f"https://example.org/{source_id}", hashlib.sha256(text.encode()).hexdigest(),
                       text, hashlib.sha256(text.encode()).hexdigest(), normalized_hash(text))


def test_conservative_clean_keeps_quantities_time_and_order():
    clean = clean_text(RAW)
    assert "![成品]" not in clean and "请提出 Issue" not in clean
    assert "鸡蛋 2 个" in clean and "番茄 3 个" in clean
    assert clean.index("2 分钟") < clean.index("3 分钟") < clean.index("5 分钟")
    assert quarantine_reason(RAW, clean) is None


def test_quarantine_mixed_recipes_and_missing_steps():
    mixed = RAW + "\n# 另一个菜谱\n"
    assert quarantine_reason(mixed, clean_text(mixed)) == "multiple_recipe_titles"
    missing = RAW.replace("## 操作", "## 说明")
    assert quarantine_reason(missing, clean_text(missing)) == "missing_steps"


def test_exact_near_distinct_and_transitive_clusters():
    assert normalized_hash("番茄 2 个。") == normalized_hash("番茄２个")
    rows = [record("a", "abcde"), record("b", "bcdef"), record("c", "cdefg"),
            record("d", "远方另外一份菜谱")]
    mapping, pairs = cluster(rows, threshold=0.5)
    assert mapping["a"] == mapping["b"] == mapping["c"]
    assert mapping["d"] != mapping["a"]
    assert cluster(list(reversed(rows)), threshold=0.5) == (mapping, pairs)
    assert len(review_queue(pairs, count=4)) == 4
    assert all(item["human_reviewed"] is False and item["human_label"] is None
               for item in review_queue(pairs))
    versions = [record("v1", "原始正文"),
                CleanRecord("v2", "v1", 2, "v1", "https://example.org/v1",
                            "raw2", "完全不同的修订正文", "clean2", "norm2")]
    version_mapping, _ = cluster(versions, threshold=0.9)
    assert version_mapping["v1"] == version_mapping["v2"]


def test_clean_run_uses_t03_stage_and_is_deterministic(tmp_path):
    store = DataStore(tmp_path / "sources.sqlite")
    source = SourceInput(source_id="one", family_id="original-one",
                         url="https://example.org/one", fetched_at=datetime.now(timezone.utc),
                         license_basis="test license", raw_text=RAW)
    version, _ = store.import_source(source)
    task = store.create_task("one", version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
    try:
        first = run_cleaning(store, tmp_path / "first", "run-v1")
        assert first["usable_count"] == 1 and first["quarantine_count"] == 0
        assert store.stage(task, "clean")["status"] == "succeeded"
        assert store.stage(task, "clean")["payload"]["text"] == clean_text(RAW)
        second = run_cleaning(store, tmp_path / "second", "run-v1")
        assert second == first
        assert (tmp_path / "first/run-v1/clean.jsonl").read_bytes() == (
            tmp_path / "second/run-v1/clean.jsonl"
        ).read_bytes()
        with pytest.raises(FileExistsError):
            run_cleaning(store, tmp_path / "first", "run-v1")
        clean_row = json.loads((tmp_path / "first/run-v1/clean.jsonl").read_text())
        assert clean_row["raw_hash"] == hashlib.sha256(RAW.encode()).hexdigest()
        assert clean_row["family_id"].startswith("family-")
    finally:
        store.close()


def test_mixed_recipe_is_quarantined_before_clean_stage(tmp_path):
    store = DataStore(tmp_path / "mixed.sqlite")
    mixed = RAW + "\n# 第二道菜\n## 必备原料和工具\n- 水 1 升\n## 操作\n1. 烧水。\n2. 倒出。\n"
    source = SourceInput(source_id="mixed", family_id="mixed", url="https://example.org/mixed",
                         fetched_at=datetime.now(timezone.utc), license_basis="test license",
                         raw_text=mixed)
    version, _ = store.import_source(source)
    task = store.create_task("mixed", version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
    try:
        result = run_cleaning(store, tmp_path / "output", "run-v1")
        assert result["quarantine_count"] == 1 and result["usable_count"] == 0
        assert store.stage(task, "clean")["status"] == "failed"
        assert store.stage(task, "labeled") is None
    finally:
        store.close()
