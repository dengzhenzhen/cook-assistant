import asyncio
import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect_app_sft as app  # noqa: E402

USAGE = dict(
    prompt_tokens=200,
    prompt_cache_hit_tokens=100,
    prompt_cache_miss_tokens=100,
    completion_tokens=15,
)


def test_tariffs():
    for hour, expected in [(8, 162), (9, 324), (12, 162), (14, 324), (18, 162)]:
        t = datetime(2026, 12, 14, hour)
        assert app.charge(USAGE, t, t, 500) == (expected, True)
        assert app.charge({}, t, t, 500) == (500, False)


def test_journals(tmp_path, monkeypatch):
    args = SimpleNamespace(
        inputs=tmp_path / "inputs",
        output=tmp_path / "out",
        limit=5,
        target=2,
        concurrency=8,
        max_cny=Decimal("0.001"),
    )
    args.inputs.write_text(
        "".join(json.dumps(dict(source_id=i, text=str(i))) + "\n" for i in [1, 1, 2, 3, 4])
    )
    calls = []

    def handle(request):
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json=dict(
                usage=USAGE, choices=[dict(finish_reason="stop", message=dict(content="{}"))]
            ),
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return await app.collect(args, client, "private-key")

    assert asyncio.run(run())["calls"] == 0
    args.max_cny = Decimal("1")
    args.limit = 1
    assert asyncio.run(run())["accepted"] == 0
    monkeypatch.setattr(app, "parse_result", lambda answer, source: None)
    args.limit = 5
    assert asyncio.run(run())["accepted"] == 2
    assert asyncio.run(run())["calls"] == 3
    assert len(calls) == 3
    assert calls[0] == app.payload("1")
    assert "private-key" not in (args.output / "records.jsonl").read_text()
    (args.output / "records.jsonl").write_text("")
    assert asyncio.run(run())["calls"] == 4
    assert calls[-1] == app.payload("4")


def test_billing_halts_survive_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "parse_result", lambda *args: None)
    for usage, reason in [
        ({}, "unknown_usage"),
        (dict(USAGE, completion_tokens=100000), "reservation_exceeded"),
    ]:
        args = SimpleNamespace(
            inputs=tmp_path / "inputs",
            output=tmp_path / reason,
            limit=2,
            target=1,
            concurrency=1,
            max_cny=Decimal("2"),
        )
        args.inputs.write_text(
            "".join(json.dumps(dict(source_id=i, text=str(i))) + "\n" for i in range(2))
        )
        calls = []

        def handle(request):
            calls.append(request.content)
            return httpx.Response(
                200,
                json=dict(
                    usage=usage if len(calls) == 1 else USAGE,
                    choices=[dict(finish_reason="stop", message=dict(content="{}"))],
                ),
            )

        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                return await app.collect(args, client, "private-key")

        report = asyncio.run(run())
        assert report["stop_reason"] == reason and report["accepted"] == 0
        assert asyncio.run(run()) == report
        assert len(calls) == 1
        args.resume_after_review = report["review_digest"]
        assert asyncio.run(run())["accepted"] == 1
        assert calls[0] != calls[1]
        assert asyncio.run(run())["stop_reason"] is None
