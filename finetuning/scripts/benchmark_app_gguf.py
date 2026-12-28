"""Offline engineering-only CPU replay. Repeat the same arguments with --resume after interruption."""

import argparse
import fcntl
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from run_app_sft import write_jsonl
from service.completion_json import strict_completion_json
from smoke_cpu_server import available_port

from recipe_distillation.t18_benchmark import _file_sha, _rss_hwm, _sha
from recipe_distillation.t18_measure import SSEMeasurement


def command(args, port):
    return [str(args.server.resolve()), "-m", str(args.model.resolve()), "-ngl", "0",
            "-t", str(args.threads), "-tb", str(args.threads), "-np", str(args.parallel),
            "-c", str(4096 * args.parallel), "--cache-ram", "0", "--no-warmup",
            "--host", "127.0.0.1", "--port", str(port)]


def read_prompts(path, limit):
    rows = [strict_completion_json(line) for line in path.read_bytes().splitlines()]
    seen = set()
    for row in rows:
        key = row["receipt"]
        ids = row["token_ids"]
        if (not isinstance(key, str) or not key.strip() or key in seen
                or not isinstance(row["prompt"], str) or not row["prompt"]
                or not isinstance(ids, list) or not ids or len(ids) + limit > 4096
                or not all(type(i) is int and i >= 0 for i in ids)):
            raise ValueError("Invalid prompt, receipt or context length")
        seen.add(key)
    if not rows:
        raise ValueError("No prompts")
    return rows


def verify_tokens(client, row):
    response = client.post("/tokenize", json=dict(content=row["prompt"], add_special=False, parse_special=True))
    response.raise_for_status()
    tokens = strict_completion_json(response.content)["tokens"]
    if tokens != row["token_ids"] or not all(type(i) is int for i in tokens):
        raise ValueError("HF and llama.cpp prompt token IDs differ")


def complete(client, row, limit):
    payload = dict(prompt=row["prompt"], temperature=0, seed=17, n_predict=limit,
                   stream=True, cache_prompt=False)
    start = time.monotonic_ns()
    collector = SSEMeasurement(row["prompt"], start)
    with client.stream("POST", "/completion", json=payload) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            collector.feed(line, time.monotonic_ns())
    end = time.monotonic_ns()
    timing = collector.result(end)
    if timing["prompt_tokens"] != len(row["token_ids"]) or timing["output_tokens"] > limit:
        raise ValueError("Unexpected server token counts")
    del timing["events"]
    timing.update(receipt=row["receipt"], started_monotonic_ns=start, ended_monotonic_ns=end)
    return dict(receipt=row["receipt"], prediction="".join(collector.content_parts)), timing


def atomic(path, value):
    temp = path.with_suffix(".pending")
    temp.write_text(json.dumps(value, allow_nan=False, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def checkpoint(out, binding, rows, resume):
    path = out / "progress.json"
    if not resume:
        state = dict(binding=binding, predictions=[], timings=[], sessions=[])
        atomic(path, state)
        return state
    state = strict_completion_json(path.read_bytes())
    answers, timings = state["predictions"], state["timings"]
    if state["binding"] != binding or len(answers) > len(rows) or len(answers) != len(timings):
        raise ValueError("Resume binding or length mismatch")
    for row, answer, timing in zip(rows[:len(answers)], answers, timings, strict=True):
        if (row["receipt"] != answer["receipt"] or row["receipt"] != timing["receipt"]
                or timing["response_content_sha256"] != _sha(answer["prediction"].encode())
                or timing["status"] != "success" or timing["prompt_tokens"] != len(row["token_ids"])):
            raise ValueError("Resume row mismatch")
    return state


def flush(out, state):
    # Single atomic journal is authoritative if interrupted between the two projections.
    atomic(out / "progress.json", state)
    for key in ("predictions", "timings"):
        write_jsonl(out / (key + ".jsonl"), state[key])


def wait_ready(client, proc):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("llama-server exited during startup")
        try:
            response = client.get("/health", timeout=2)
            if response.status_code != 503:
                response.raise_for_status()
                return
        except httpx.TransportError:
            pass
        time.sleep(0.05)
    raise TimeoutError("llama-server did not become ready")


def measure(args, state, rows):
    out = args.output
    port = available_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith("LLAMA_ARG_")}
    env["CUDA_VISIBLE_DEVICES"] = ""
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=600) as client, \
            (out / "server.log").open("ab") as log:
        start = time.monotonic_ns()
        proc = subprocess.Popen(command(args, port), env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_ready(client, proc)
            session = dict(cold_start_ms=(time.monotonic_ns() - start) / 1e6,
                           start_row=len(state["predictions"]) + 1, vm_hwm_bytes=_rss_hwm(proc.pid))
            state["sessions"].append(session)
            offset = len(state["predictions"])
            for row in rows[offset:]:
                verify_tokens(client, row)
            with ThreadPoolExecutor(max_workers=args.parallel) as pool:
                for i in range(offset, len(rows), args.parallel):
                    batch = rows[i:i+args.parallel]
                    results = list(pool.map(lambda r: complete(client, r, args.limit_tokens), batch))
                    peak = _rss_hwm(proc.pid)
                    if not peak:
                        raise RuntimeError("Missing llama-server VmHWM")
                    session["vm_hwm_bytes"] = peak
                    for answer, timing in results:
                        timing.update(session=len(state["sessions"]), wave=i // args.parallel + 1,
                                      vm_hwm_bytes=peak)
                        state["predictions"].append(answer)
                        state["timings"].append(timing)
                    flush(out, state)
                    print(f"{len(state['predictions'])}/{len(rows)}", flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def run(args):
    if args.threads < 1 or not 1 <= args.limit_tokens <= 2048:
        raise ValueError("Expected positive threads and 1..2048 output tokens")
    rows = read_prompts(args.prompts, args.limit_tokens)
    binding = dict(scope="engineering_only", model_sha256=_file_sha(args.model),
                   server_sha256=_file_sha(args.server), prompts_sha256=_file_sha(args.prompts),
                   threads=args.threads, parallel=args.parallel, limit_tokens=args.limit_tokens,
                   context_per_slot=4096, gpu_layers=0, cache_prompt=False, cache_ram=0,
                   temperature=0, seed=17, warmup=False)
    out = args.output
    if not args.resume:
        out.mkdir(parents=True, exist_ok=False, mode=0o700)
    if out.is_symlink() or any(p.is_symlink() for p in out.iterdir()):
        raise ValueError("Output symlinks are not supported")
    with (out / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = checkpoint(out, binding, rows, args.resume)
        if len(state["predictions"]) < len(rows):
            measure(args, state, rows)
        flush(out, state)
        atomic(out / "report.json", dict(binding=binding, sessions=state["sessions"], count=len(rows),
               vm_hwm_bytes=max(s["vm_hwm_bytes"] for s in state["sessions"]),
               predictions_sha256=_file_sha(out / "predictions.jsonl"),
               timings_sha256=_file_sha(out / "timings.jsonl")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("model", "server", "prompts", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--parallel", type=int, choices=[1, 2, 4], default=1)
    parser.add_argument("--limit-tokens", type=int, default=2048)
    parser.add_argument("--resume", action="store_true")
    run(parser.parse_args())
