"""Independent boundary checks for T02 smoke commands."""

import importlib.util
import io
import json
import sys
from pathlib import Path
from urllib.error import HTTPError

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "smoke_cpu_server.py"
SPEC = importlib.util.spec_from_file_location("t02_cpu_smoke_qa", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_cpu_smoke_waits_through_startup_503_and_cleans_server(monkeypatch, tmp_path):
    server = tmp_path / "llama-server"
    model = tmp_path / "model.gguf"
    prompt = tmp_path / "prompt.txt"
    for path in (server, model):
        path.write_bytes(b"fixture")
    prompt.write_text("<think>\n\n</think>Return JSON")
    output = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", [
        str(SCRIPT), "--server", str(server), "--model", str(model),
        "--prompt", str(prompt), "--output", str(output), "--timeout", "2",
    ])
    monkeypatch.setattr(MODULE, "available_port", lambda: 12345)
    monkeypatch.setattr(MODULE.time, "sleep", lambda _: None)

    class FakeProcess:
        returncode = 0
        terminated = False

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout):
            return self.returncode

    process = FakeProcess()
    monkeypatch.setattr(MODULE.subprocess, "Popen", lambda *args, **kwargs: process)

    class Response(io.BytesIO):
        status = 200

    class Opener:
        calls = 0
        methods = []

        def open(self, request, timeout):
            self.calls += 1
            self.methods.append(request.get_method())
            if self.calls == 1:
                raise HTTPError(request.full_url, 503, "loading", {}, None)
            return Response(json.dumps({"content": '{"ok": true}'}).encode())

    opener = Opener()
    monkeypatch.setattr(MODULE, "build_opener", lambda *args: opener)
    MODULE.main()
    assert opener.calls == 3
    assert opener.methods == ["GET", "GET", "POST"]
    assert process.terminated
    assert json.loads((output / "cpu-server-summary.json").read_text())["status"] == "PASS"


def test_cpu_smoke_timeout_terminates_server(monkeypatch, tmp_path):
    server = tmp_path / "llama-server"
    model = tmp_path / "model.gguf"
    prompt = tmp_path / "prompt.txt"
    for path in (server, model):
        path.write_bytes(b"fixture")
    prompt.write_text("<think>\n\n</think>Return JSON")
    monkeypatch.setattr(sys, "argv", [
        str(SCRIPT), "--server", str(server), "--model", str(model),
        "--prompt", str(prompt), "--output", str(tmp_path / "out"), "--timeout", "0",
    ])
    monkeypatch.setattr(MODULE, "available_port", lambda: 12345)

    class FakeProcess:
        terminated = False

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout):
            return 0

    process = FakeProcess()
    monkeypatch.setattr(MODULE.subprocess, "Popen", lambda *args, **kwargs: process)
    with pytest.raises(TimeoutError, match="timed out"):
        MODULE.main()
    assert process.terminated
