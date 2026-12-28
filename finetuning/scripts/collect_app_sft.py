"""Collect engineering-only examples. Keep both append-only journals for resume."""

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from service.deepseek import SYSTEM, AIError, parse_result  # noqa: E402

URL = "https://api.deepseek.com/chat/completions"
BJ = timezone(timedelta(hours=8))
MAX_TOKENS = 2500


def payload(text):
    return dict(
        model="deepseek-flash",
        messages=[dict(role="system", content=SYSTEM), dict(role="user", content=text)],
        response_format={"type": "json_object"},
        thinking={"type": "disabled"},
        stream=False,
        max_tokens=MAX_TOKENS,
    )


def peak(t):
    return t.weekday() < 5 and (9 <= t.hour < 12 or 14 <= t.hour < 18)


def charge(usage, start, end, reserve):
    if not isinstance(usage, dict):
        return reserve, False
    p, h, m, c = (
        usage.get(k)
        for k in (
            "prompt_tokens",
            "prompt_cache_hit_tokens",
            "prompt_cache_miss_tokens",
            "completion_tokens",
        )
    )
    if any(type(n) is not int or n < 0 for n in (p, h, m, c)) or h + m != p or not p or not c:
        return reserve, False
    rate = 2 if peak(start) or peak(end) else 1
    return ((2 * h + 100 * m + 400 * c) * rate + 99) // 100, True


def append(file, row):
    file.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    file.flush()
    os.fsync(file.fileno())


async def fetch(client, key, body, row):
    start = datetime.fromisoformat(row["started"])
    result = None
    response = None
    usage = None
    status = None
    answer = None
    reason = None
    try:
        result = await client.post(URL, headers={"Authorization": "Bearer " + key}, content=body)
        status = result.status_code
        if key in result.text:
            reason = "credential_echo"
        else:
            response = result.json()
            usage = response.get("usage")
            if status != 200:
                reason = f"http_{status}"
            else:
                choice = response["choices"][0]
                answer = choice["message"]["content"]
                if choice["finish_reason"] != "stop":
                    reason = "incomplete"
                elif not isinstance(answer, str):
                    reason = "invalid_content"
                else:
                    parse_result(answer, "text")
    except AIError as exc:
        reason = "validation: " + exc.validation_hint
    except httpx.HTTPError:
        reason = "transport"
    except (KeyError, IndexError, ValueError, TypeError, AttributeError, RecursionError):
        if response is None and result is not None:
            response = result.text
        reason = "invalid_response"
    end = datetime.now(BJ)
    cost, known = charge(usage, start, end, row["reserved_micro_cny"])
    if not known:
        reason = "unknown_usage"
    elif cost > row["reserved_micro_cny"]:
        reason = "reservation_exceeded"
    return dict(
        **row,
        finished=end.isoformat(),
        status=status,
        response=response,
        usage=usage,
        answer=answer,
        accepted=reason is None,
        reason=reason,
        cost_micro_cny=cost,
        usage_known=known,
    )


async def collect(args, client, key):
    budget = int(args.max_cny * 1000000)
    args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (
        (args.output / "reservations.jsonl").open("a+", encoding="utf8") as pending,
        (args.output / "records.jsonl").open("a+", encoding="utf8") as records,
    ):
        fcntl.flock(pending, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pending.seek(0)
        records.seek(0)
        seen = set()
        costs = {}
        accepted = 0
        for line in pending:
            row = json.loads(line)
            seen.add(row["source"]["source_id"])
            costs[row["request_sha256"]] = row["reserved_micro_cny"]
        completed = set()
        halt = None
        failures = 0
        review = args.output / "reviewed.jsonl"
        reviewed = set()
        if review.exists():
            reviewed = {json.loads(line)["digest"] for line in review.read_text().splitlines()}
        for line in records:
            row = json.loads(line)
            digest = row["request_sha256"]
            if digest not in costs or digest in completed:
                raise ValueError("inconsistent journals")
            completed.add(digest)
            costs[digest] = row["cost_micro_cny"]
            anomaly = not row["usage_known"] or costs[digest] > row["reserved_micro_cny"]
            valid = row["accepted"] and not anomaly
            accepted += valid
            failures = 0 if valid else failures + 1
            if anomaly or row["status"] != 200 or failures >= 8:
                halt = (
                    digest,
                    row.get("stop_reason")
                    or ("billing_anomaly" if anomaly else "provider_failure"),
                )
                if digest in reviewed:
                    halt = None
                    failures = 0
        spent = sum(costs.values())
        active = set()
        if halt and getattr(args, "resume_after_review", None) == halt[0]:
            with review.open("a") as audit:
                append(audit, dict(digest=halt[0], time=datetime.now(BJ).isoformat()))
            failures = 0
            halt = None
        stopped = bool(halt)
        retry = None
        with args.inputs.open(encoding="utf8") as inputs:
            while True:
                while (
                    not stopped
                    and len(costs) < args.limit
                    and accepted + len(active) < args.target
                    and len(active) < args.concurrency
                ):
                    line = retry if retry is not None else next(inputs, None)
                    retry = None
                    if line is None:
                        stopped = True
                        break
                    source = json.loads(line)
                    if key in json.dumps(source, ensure_ascii=False):
                        raise ValueError("credential in input")
                    if source["source_id"] in seen or not source["text"].strip():
                        continue
                    body = json.dumps(payload(source["text"]), ensure_ascii=False).encode()
                    digest = hashlib.sha256(body).hexdigest()
                    if digest in costs:
                        continue
                    # UTF-8 bytes bound text tokens. Include chat framing and peak pricing
                    # even across tariff transitions, with a further 10% margin.
                    reserve = ((len(body) + 512 + 4 * MAX_TOKENS) * 22 + 9) // 10
                    if spent + reserve > budget:
                        if active:
                            retry = line
                        else:
                            stopped = True
                        break
                    row = dict(
                        source=source,
                        request_sha256=digest,
                        endpoint=URL,
                        model="deepseek-flash",
                        started=datetime.now(BJ).isoformat(),
                        reserved_micro_cny=reserve,
                        engineering_only=True,
                    )
                    append(pending, row)
                    seen.add(source["source_id"])
                    costs[digest] = reserve
                    spent += reserve
                    active.add(asyncio.create_task(fetch(client, key, body, row)))
                if not active:
                    break
                done, active = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    row = task.result()
                    spent += row["cost_micro_cny"] - row["reserved_micro_cny"]
                    accepted += row["accepted"]
                    failures = 0 if row["accepted"] else failures + 1
                    if (
                        failures >= 8
                        or row["status"] != 200
                        or not row["usage_known"]
                        or row["cost_micro_cny"] > row["reserved_micro_cny"]
                    ):
                        stopped = True
                        row["stop_reason"] = (
                            row["reason"]
                            if not row["usage_known"]
                            or row["status"] != 200
                            or row["cost_micro_cny"] > row["reserved_micro_cny"]
                            else "consecutive_failures"
                        )
                        halt = (row["request_sha256"], row["stop_reason"])
                    append(records, row)
                    print(
                        json.dumps(
                            dict(
                                calls=len(costs),
                                accepted=accepted,
                                in_flight=len(active),
                                cost_micro_cny=spent,
                                halt=halt,
                            )
                        ),
                        file=sys.stderr,
                        flush=True,
                    )
        if spent > budget and not halt:
            halt = (None, "budget_exceeded")
        return dict(
            calls=len(costs),
            accepted=accepted,
            cost_micro_cny=spent,
            stop_reason=halt[1] if halt else None,
            review_digest=halt[0] if halt else None,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("target", "limit"):
        parser.add_argument("--" + name, type=int, required=True)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--max-cny", type=Decimal, required=True)
    parser.add_argument("--allow-paid", action="store_true")
    parser.add_argument(
        "--resume-after-review",
        metavar="SHA256",
        help="Acknowledge the reported incident after checking billing. Never resends prior calls.",
    )
    args = parser.parse_args()
    key = os.environ.get("COOK_DEEPSEEK_API_KEY")
    if (
        not args.allow_paid
        or not key
        or not args.max_cny.is_finite()
        or min(args.max_cny, args.target, args.limit, args.concurrency) <= 0
    ):
        parser.error("require --allow-paid, API key and positive finite limits")

    async def run():
        async with httpx.AsyncClient(
            timeout=120, trust_env=False, headers={"Content-Type": "application/json"}
        ) as client:
            return await collect(args, client, key)

    summary = asyncio.run(run())
    print(json.dumps(summary))
    return int(bool(summary["stop_reason"]) or summary["accepted"] < args.target)


if __name__ == "__main__":
    sys.exit(main())
