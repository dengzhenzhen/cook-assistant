import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_app_dependencies as audit  # noqa: E402


def test_weak_components_and_separate_failures():
    raw = json.dumps(dict(tasks=[dict(id="a", dependencies=["b"]), dict(id="b"), dict(id="c")]))
    result = audit.inspect(
        [("one", raw), ("two", "{"), ("three", '{"tasks":[{"id":"a","dependencies":["missing"]}]}')]
    )
    assert result["review_count"] == 1
    assert result["review"][0]["components"] == [["a", "b"], ["c"]]
    assert result["review"][0]["app_parse"] is False
    assert [r["line"] for r in result["errors"]] == [1, 2, 3]
    assert result["errors"][2]["graph_error"] == "KeyError"


def test_valid_parallel_tasks():
    tasks = [dict(id=k, name=k, duration_seconds=50) for k in ("a", "b")]
    result = audit.inspect([("one", json.dumps(dict(name="汤", tasks=tasks)))])
    assert len(result["review"]) == 1
    assert result["errors"] == []


@pytest.mark.parametrize("problem", ["missing", "duplicate", "binding", "reorder"])
def test_reject_artifact_mismatch(tmp_path, monkeypatch, problem):
    val = [dict(receipt=f"{i:064x}") for i in range(16)]
    monkeypatch.setattr(audit, "dataset", lambda data: ([], val))
    (tmp_path / "manifest.json").write_text("{}")
    binding = dict(
        training=dict(
            manifest=audit._file_sha(tmp_path / "manifest.json"),
            config=audit._file_sha(audit.CONFIG),
            student=json.loads(audit.ENV.read_bytes())["student"],
        )
    )
    (tmp_path / "binding.json").write_text(json.dumps(binding))
    report = dict(count=16, rows=val, binding={} if problem == "binding" else binding)
    (tmp_path / "report.json").write_text(json.dumps(report))
    rows = {"missing": val[:-1], "duplicate": val + [val[0]], "reorder": val[::-1], "binding": val}[
        problem
    ]
    (tmp_path / "adapter.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(ValueError):
        audit.audit(tmp_path, tmp_path)
