"""Run a local llama-server CPU JSON compatibility smoke with a pinned prompt.

The model and server binary must already be built; this script makes no paid or
external API calls. Outputs stay in the ignored local artifacts directory.
"""

import argparse
import json
import socket
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


def available_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_health(opener, port: int, process, deadline: float) -> int:
    """Wait through model-loading 503s; other HTTP failures are terminal."""
    request = Request(f"http://127.0.0.1:{port}/health", method="GET")
    loading_responses = 0
    while True:
        if process.poll() is not None:
            raise RuntimeError(f"llama-server exited before readiness: {process.returncode}")
        if time.monotonic() >= deadline:
            raise TimeoutError(f"llama-server health timed out after {loading_responses} loading responses")
        try:
            with opener.open(request, timeout=2) as response:
                if response.status != 200:
                    raise RuntimeError(f"unexpected llama-server health HTTP {response.status}")
            return loading_responses
        except HTTPError as error:
            if error.code != 503:
                raise
            loading_responses += 1
        except (URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(0.25)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, default=Path("finetuning/cache/llama.cpp/build-cpu/bin/llama-server"))
    parser.add_argument("--model", type=Path, default=Path("finetuning/artifacts/t02-smoke/qwen3-0.6b-f16.gguf"))
    parser.add_argument("--prompt", type=Path, default=Path("finetuning/artifacts/t02-smoke/prompt.txt"))
    parser.add_argument("--output", type=Path, default=Path("finetuning/artifacts/t02-smoke"))
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()

    for path in (args.server, args.model, args.prompt):
        if not path.is_file():
            parser.error(f"missing input: {path}")
    prompt = args.prompt.read_text()
    if "<think>\n\n</think>" not in prompt:
        parser.error("prompt is not the pinned non-thinking template")
    args.output.mkdir(parents=True, exist_ok=True)
    port = available_port()
    command = [str(args.server.resolve()), "-m", str(args.model.resolve()), "-ngl", "0",
               "-t", "4", "-c", "512", "--host", "127.0.0.1", "--port", str(port),
               "--no-warmup"]
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + args.timeout
    with (args.output / "cpu-server-run.log").open("w") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            loading_responses = wait_for_health(opener, port, process, deadline)
            payload = json.dumps({
                "prompt": prompt, "n_predict": 32, "seed": 7,
                "temperature": 0.7, "top_p": 0.8, "top_k": 20,
                "stream": False, "cache_prompt": False,
            }).encode()
            request = Request(
                f"http://127.0.0.1:{port}/completion", data=payload,
                headers={"Content-Type": "application/json"}, method="POST",
            )
            if time.monotonic() >= deadline:
                raise TimeoutError("llama-server became ready after the request deadline")
            with opener.open(request, timeout=min(10, max(1, deadline - time.monotonic()))) as response:
                raw = json.load(response)
                http_status = response.status
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)

    (args.output / "cpu-server-response.json").write_text(
        json.dumps(raw, ensure_ascii=False, indent=2) + "\n",
    )
    content = raw.get("content", "")
    try:
        parsed = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        parsed = None
    passed = http_status == 200 and parsed == {"ok": True}
    summary = {
        "status": "PASS" if passed else "FAIL", "backend": "llama-server",
        "gpu_layers": 0, "threads": 4, "context": 512,
        "http_status": http_status, "content": content,
        "parsed": parsed, "tokens_evaluated": raw.get("tokens_evaluated"),
        "tokens_predicted": raw.get("tokens_predicted"),
        "health_loading_503_responses": loading_responses,
    }
    (args.output / "cpu-server-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not passed:
        raise SystemExit("CPU server did not return the expected JSON object")


if __name__ == "__main__":
    main()
