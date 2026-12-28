import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import benchmark_app_gguf as bench  # noqa: E402

ROW = dict(receipt="one", prompt="问题", token_ids=[1, 2])


def test_stream_and_token_parity(monkeypatch):
    def handler(request):
        data = json.loads(request.content)
        if request.url.path == "/tokenize":
            assert data == dict(content="问题", add_special=False, parse_special=True)
            return httpx.Response(200, json=dict(tokens=[1, 2]))
        assert data == dict(prompt="问题", temperature=0, seed=17, n_predict=8,
                            stream=True, cache_prompt=False)
        events = [dict(content="", stop=False), dict(content="结果", stop=False),
                  dict(content="", stop=True, prompt="问题", truncated=False, tokens_evaluated=2,
                       tokens_predicted=2, stop_type="eos",
                       timings=dict(prompt_n=2, predicted_n=2, prompt_ms=2, predicted_ms=4))]
        return httpx.Response(200, text="".join(f"data: {json.dumps(e)}\n\n" for e in events))

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1") as client:
        bench.verify_tokens(client, ROW)
        with pytest.raises(ValueError, match="token IDs"):
            bench.verify_tokens(client, dict(ROW, token_ids=[1, 3]))
        clock = iter(range(0, 100000000, 1000000))
        monkeypatch.setattr(bench.time, "monotonic_ns", lambda: next(clock))
        answer, timing = bench.complete(client, ROW, 8)
    assert answer == dict(receipt="one", prediction="结果")
    assert timing["ttft_ms"] == 3 and timing["total_ms"] == 7
    assert timing["server_decode_ms"] == 4 and timing["output_tokens"] == 2


def test_atomic_resume_recovers_both_files_and_rejects_changes(tmp_path):
    state = bench.checkpoint(tmp_path, {"v": 1}, [ROW], False)
    state["predictions"].append(dict(receipt="one", prediction="ok"))
    state["timings"].append(dict(status="success", receipt="one", prompt_tokens=2,
                                 response_content_sha256=bench._sha(b"ok")))
    bench.flush(tmp_path, state)
    (tmp_path / "timings.jsonl").write_text("interrupted")
    restored = bench.checkpoint(tmp_path, {"v": 1}, [ROW], True)
    bench.flush(tmp_path, restored)
    assert json.loads((tmp_path / "timings.jsonl").read_text()) == state["timings"][0]
    with pytest.raises(ValueError):
        bench.checkpoint(tmp_path, {"v": 2}, [ROW], True)
    state["predictions"][0]["prediction"] = "changed"
    bench.atomic(tmp_path / "progress.json", state)
    with pytest.raises(ValueError):
        bench.checkpoint(tmp_path, {"v": 1}, [ROW], True)


@pytest.mark.parametrize("parallel", [1, 2, 4])
def test_command_and_input_constraints(parallel, tmp_path):
    args = SimpleNamespace(model=tmp_path, server=tmp_path, threads=6, parallel=parallel)
    cmd = bench.command(args, 1234)
    for flag, value in [("-c", parallel * 4096), ("-np", parallel), ("-ngl", 0),
                        ("--cache-ram", 0), ("--host", "127.0.0.1"), ("-t", 6)]:
        assert cmd[cmd.index(flag) + 1] == str(value)
    path = tmp_path / "rows"
    path.write_text((json.dumps(ROW) + "\n") * 2)
    with pytest.raises(ValueError):
        bench.read_prompts(path, 2048)
    path.write_text(json.dumps(dict(ROW, token_ids=[1] * 2049)))
    with pytest.raises(ValueError):
        bench.read_prompts(path, 2048)
