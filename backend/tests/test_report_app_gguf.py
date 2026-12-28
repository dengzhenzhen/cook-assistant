import importlib
import json
from pathlib import Path

import pytest


@pytest.fixture
def tool(monkeypatch):
    root = Path(__file__).resolve().parents[2] / "finetuning"
    for folder in ("src", "scripts"):
        monkeypatch.syspath_prepend(str(root / folder))
    return importlib.import_module("report_app_gguf")


def dump(path, obj):
    path.write_text(json.dumps(obj))


def lines(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def test_end_to_end_anonymous_groups_and_tamper_rejection(tool, tmp_path, monkeypatch):
    data, hf, cpu = (tmp_path / k for k in ("data", "hf", "cpu"))
    for path in (data, hf, cpu):
        path.mkdir()
    keys = [f"{i:064x}" for i in range(48)]
    monkeypatch.setattr(tool, "ORDER_SHA", tool._sha("\n".join(keys).encode()))
    text = "私密原文炒菜"
    messages = [dict(role="system", content="sys"), dict(role="user", content=text)]
    lines(data / "all.jsonl", [dict(receipt=k, messages=messages) for k in keys])
    dump(data / "all-actions.json", [dict(receipt=k, actions=[
        dict(quote="炒菜", food_regex="菜", action_regex="炒")]) for k in keys])
    lines(hf / "prompts.jsonl", [dict(receipt=k, prompt="sys"+text, token_ids=[3]) for k in keys])
    outputs = [dict(receipt=k, prediction="{}" if i == 40 else "broken") for i, k in enumerate(keys)]
    stats = [dict(receipt=k, output_tokens=2) for k in keys]
    for stage in ("adapter", "merged"):
        lines(hf / (stage + ".jsonl"), outputs)
    dump(hf / "report.json", dict(files={p.name: tool._file_sha(p) for p in hf.iterdir()},
         count=48, validation_sha256=tool._file_sha(data / "all.jsonl"), batch_size=4,
         do_sample=False, num_beams=1, max_new_tokens=2048, context=4096, adapter=stats, merged=stats))
    for stage in tool.CPU:
        folder = cpu / stage
        folder.mkdir()
        model = cpu / (stage + ".gguf")
        model.write_bytes(stage.encode())
        lines(folder / "predictions.jsonl", outputs)
        timings = [dict(stat, prompt_tokens=1, total_ms=10, ttft_ms=1, decode_tokens_per_second=250,
                        session=1, wave=i+1, status="success", vm_hwm_bytes=10, started_monotonic_ns=0,
                        ended_monotonic_ns=10000000, response_content_sha256=tool._sha(outputs[i]["prediction"].encode()))
                   for i, stat in enumerate(stats)]
        lines(folder / "timings.jsonl", timings)
        binding = dict(scope="engineering_only", model_sha256=tool._file_sha(model),
                       prompts_sha256=tool._file_sha(hf / "prompts.jsonl"), parallel=1, limit_tokens=2048,
                       context_per_slot=4096, gpu_layers=0, cache_prompt=False, cache_ram=0, temperature=0,
                       seed=17, warmup=False, server_sha256="a"*64, threads=6)
        dump(folder / "report.json", dict(binding=binding, count=48, vm_hwm_bytes=10,
             sessions=[dict(start_row=1, cold_start_ms=7, vm_hwm_bytes=10)],
             predictions_sha256=tool._file_sha(folder / "predictions.jsonl"),
             timings_sha256=tool._file_sha(folder / "timings.jsonl")))
    result = tool.report(data, hf, cpu)
    assert set(tool.report(data, hf, cpu, cpu_only=True)["stages"]) == set(tool.CPU)
    assert text not in json.dumps(result, ensure_ascii=False)
    groups = result["stages"]["q4_k_m"]["groups"]
    assert [group["count"] for group in groups.values()] == [16, 32, 31, 48]
    assert groups["new32"]["passed"]["strict_json"] == 1
    assert groups["independent31"]["passed"]["strict_json"] == 0
    assert groups["all48"]["total_ms"]["p95"] == 10
    assert result["stages"]["adapter"]["paired_vs_f16"]["all48"]["scheduled"]["ties"] == 48
    for path in (model, folder / "timings.jsonl", folder / "predictions.jsonl", hf / "prompts.jsonl"):
        raw = path.read_bytes()
        path.write_bytes(raw + b" ")
        with pytest.raises(ValueError):
            tool.report(data, hf, cpu)
        path.write_bytes(raw)
    lines(data / "all.jsonl", [dict(receipt=k, messages=messages) for k in reversed(keys)])
    with pytest.raises(ValueError, match="cohort"):
        tool.report(data, hf, cpu)
