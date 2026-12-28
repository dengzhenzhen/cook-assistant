"""Independent T06 checks for conservative cleaning and downstream isolation."""

import hashlib
from datetime import datetime, timezone

import pytest

from recipe_distillation.cleaning import (
    CleanRecord,
    clean_text,
    cluster,
    normalized_hash,
    quarantine_reason,
    run_cleaning,
)
from recipe_distillation.contract import TaskMode
from recipe_distillation.data_store import DataStore, SourceInput

RECIPE = (
    "# 番茄炒蛋\n\n## 必备原料和工具\n- 鸡蛋 2 个\n- 番茄 3 个\n"
    "## 操作\n1. 切番茄 2 分钟。\n2. 鸡蛋入锅翻炒 3 分钟。\n"
    "3. 加入番茄继续翻炒，直到出汁后盛入盘中。\n"
)


def make_record(task_id, text, family_id=None):
    digest = hashlib.sha256(text.encode()).hexdigest()
    return CleanRecord(task_id, task_id, 1, family_id or task_id,
                       f"https://example.org/{task_id}", digest, text, digest,
                       normalized_hash(text))


def test_clean_keeps_all_non_image_recipe_lines_and_rejects_mixed_source():
    raw = (RECIPE + "![成品图](./1.jpg)\n"
           "如果您遵循本指南的制作流程而发现有问题或可以改进的流程，请提出 Issue 或 Pull request 。\n")
    clean = clean_text(raw)
    assert clean == RECIPE
    assert quarantine_reason(raw, clean) is None
    mixed = raw + "# 另一道菜\n## 必备原料和工具\n- 水 1 升\n## 操作\n1. 烧水。\n2. 倒水。\n"
    assert quarantine_reason(mixed, clean_text(mixed)) == "multiple_recipe_titles"


def test_exact_near_and_original_family_clusters_are_order_independent():
    rows = [
        make_record("a", "鸡蛋 ２ 个。番茄 3 个。先切番茄再打鸡蛋随后入锅翻炒三分钟。"),
        make_record("b", "鸡蛋2个番茄3个先切番茄再打鸡蛋随后入锅翻炒三分钟"),
        make_record("c", "鸡蛋2个番茄4个先切番茄再打鸡蛋随后入锅翻炒三分钟"),
        make_record("d", "完全不同的做法", "origin-pair"),
        make_record("e", "另一个截然不同版本", "origin-pair"),
    ]
    mapping, pairs = cluster(rows, threshold=0.7)
    assert mapping["a"] == mapping["b"] == mapping["c"]
    assert mapping["d"] == mapping["e"] != mapping["a"]
    assert cluster(list(reversed(rows)), threshold=0.7) == (mapping, pairs)


def test_quarantined_source_cannot_claim_downstream_label_stage(tmp_path):
    store = DataStore(tmp_path / "sources.sqlite")
    mixed = RECIPE + "# 另一道菜\n## 必备原料和工具\n- 水 1 升\n## 操作\n1. 烧水。\n2. 倒水。\n"
    try:
        source = SourceInput(source_id="mixed", family_id="mixed",
                             url="https://example.org/mixed", fetched_at=datetime.now(timezone.utc),
                             license_basis="test license", raw_text=mixed)
        version, _ = store.import_source(source)
        task = store.create_task("mixed", version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
        result = run_cleaning(store, tmp_path / "runs", "qa-mixed")
        assert result["quarantine_count"] == 1 and result["usable_count"] == 0
        assert store.stage(task, "clean")["status"] == "failed"
        with pytest.raises(ValueError, match="previous layer must succeed"):
            store.claim_stage(task, "labeled")
    finally:
        store.close()
