"""T05 bounded Search/Fetch collection of source recipe text, not model answers."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from uuid import uuid4

import httpx

from .contract import TaskMode
from .data_store import DataStore, SourceInput

API_ORIGIN = "https://api.deepseek.com"
REQUEST_PRICE_USD = 0.00075
ACTION_WORDS = ("加入", "放入", "翻炒", "煮", "蒸", "烤", "搅拌", "切", "焖", "炖", "腌", "煎")
LOGIN_WORDS = ("登录后可见", "请先登录", "扫码登录", "注册后查看", "登录查看全文")
SENSITIVE_QUERY = ("token", "key", "secret", "password", "credential", "auth", "session")


def safe_source_url(url: str) -> str:
    if not isinstance(url, str) or len(url) > 2048 or any(ord(char) < 32 for char in url):
        raise ValueError("invalid source URL")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValueError("invalid source URL") from None
    host = parsed.hostname
    if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
        raise ValueError("source URL must be public HTTP(S) without credentials")
    if port is not None and port not in {80, 443}:
        raise ValueError("nonstandard source URL port is forbidden")
    host = host.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("private source host is forbidden")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or not re.fullmatch(r"[a-z0-9.-]+", host):
            raise ValueError("invalid public source host") from None
        if all(re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", label) for label in host.split(".")):
            raise ValueError("ambiguous numeric source host") from None
    else:
        if not address.is_global:
            raise ValueError("private source IP is forbidden")
    if any(any(word in key.lower() for word in SENSITIVE_QUERY) for key, _ in parse_qsl(parsed.query)):
        raise ValueError("credential-like URL query is forbidden")
    if parsed.netloc.endswith("."):
        raise ValueError("ambiguous source host")
    return urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path or "/", parsed.query, ""))


def full_recipe_text(content: object) -> str:
    """Conservatively require actual page body, not a search snippet or summary."""
    if not isinstance(content, str):
        raise ValueError("empty_body")
    text = content.strip()
    if not text:
        raise ValueError("empty_body")
    if len(text) < 80 or len(text) > 20000:
        raise ValueError("incomplete_body")
    if any(word in text for word in LOGIN_WORDS):
        raise ValueError("login_wall")
    if not any(word in text for word in ("食材", "材料", "用料", "原料")):
        raise ValueError("missing_ingredients_section")
    numbered_steps = re.findall(r"(?m)^\s*\d+[.、)]\s+\S", text)
    has_markdown_steps = bool(re.search(r"(?m)^#{1,4}\s*(?:操作|做法|步骤)\s*$", text))
    if sum(text.count(word) for word in ACTION_WORDS) < 2 and not (
        has_markdown_steps and len(numbered_steps) >= 2
    ):
        raise ValueError("missing_cooking_steps")
    return content


@dataclass(frozen=True)
class Attempt:
    kind: str
    status_code: int | None
    error_code: str | None
    billable: bool
    result_count: int
    content_chars: int
    estimated_cost_usd: float
    reservation_id: str | None = None


class RequestFailure(RuntimeError):
    def __init__(self, code: str, attempts: list[Attempt], retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.attempts = attempts
        self.retryable = retryable


class CallBudget:
    """Reserve worst-case per-call spend before issuing any HTTP request."""

    def __init__(self, max_calls: int = 0, max_cost_usd: float = 0, allow_paid: bool = False,
                 simulated: bool = False, price_per_call_usd: float = REQUEST_PRICE_USD,
                 persistent_budget=None):
        self.max_calls = max_calls
        self.max_cost_usd = max_cost_usd
        self.price_per_call_usd = price_per_call_usd
        self.simulated = simulated
        self.allow_paid = allow_paid
        self.persistent_budget = persistent_budget
        self._validate()
        self.calls = 0
        self.reserved_usd = Decimal(0)
        self.lock = threading.Lock()

    def _validate(self) -> None:
        if (type(self.max_calls) is not int or self.max_calls < 0 or
                any(type(value) not in (int, float) or not math.isfinite(value) or value < 0
                    for value in (self.max_cost_usd, self.price_per_call_usd)) or
                type(self.allow_paid) is not bool or type(self.simulated) is not bool):
            raise ValueError("invalid call budget")
        if not self.simulated and (not self.allow_paid or self.max_calls == 0 or
                                   self.max_cost_usd <= 0):
            raise ValueError("live API requires --allow-paid and positive call and USD limits")

    def reserve(self, *, kind: str = "generic") -> str | None:
        with self.lock:
            self._validate()
            amount = Decimal(str(self.price_per_call_usd))
            if self.persistent_budget is not None and not self.simulated:
                amount = max(amount, Decimal(str(self.persistent_budget.price_usd)))
            if (self.calls >= self.max_calls
                    or self.reserved_usd + amount > Decimal(str(self.max_cost_usd))):
                raise RequestFailure("budget_exhausted", [])
            reservation_id = None
            if self.persistent_budget is not None and not self.simulated:
                reservation_id = uuid4().hex
                try:
                    self.persistent_budget.reserve(reservation_id, usd=str(amount), kind=kind)
                except ValueError as error:
                    if "exhausted" in str(error):
                        raise RequestFailure("budget_exhausted", []) from error
                    raise
            self.calls += 1
            self.reserved_usd += amount
            return reservation_id


class DomainGate:
    """Per-target-host concurrency and minimum interval, shared across worker calls."""

    def __init__(self, concurrency: int = 2, interval_seconds: float = 0.2):
        if concurrency < 1 or interval_seconds < 0:
            raise ValueError("invalid domain rate limit")
        self.concurrency = concurrency
        self.interval = interval_seconds
        self.lock = threading.Lock()
        self.semaphores: dict[str, threading.Semaphore] = {}
        self.next_at: dict[str, float] = {}

    def enter(self, host: str) -> threading.Semaphore:
        with self.lock:
            semaphore = self.semaphores.setdefault(host, threading.Semaphore(self.concurrency))
        semaphore.acquire()
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_at.get(host, now))
            self.next_at[host] = slot + self.interval
        if slot > now:
            time.sleep(slot - now)
        return semaphore


class DeepSeekClient:
    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None,
                 timeout: float = 10, max_attempts: int = 3, backoff_seconds: float = 0.25,
                 gate: DomainGate | None = None):
        if not api_key or max_attempts < 1 or timeout <= 0:
            raise ValueError("API client needs a key, timeout and retry limit")
        self.simulated = isinstance(transport, httpx.MockTransport)
        self.max_attempts = max_attempts
        self.backoff = backoff_seconds
        self.gate = gate or DomainGate()
        self.http = httpx.Client(
            base_url=API_ORIGIN, headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout, follow_redirects=False, trust_env=False, transport=transport,
        )

    def close(self) -> None:
        self.http.close()

    def request(self, kind: str, payload: dict, budget: CallBudget, deadline: float,
                target_host: str = "api.deepseek.com") -> tuple[dict, list[Attempt]]:
        if kind not in {"search", "fetch"}:
            raise ValueError("unknown DeepSeek endpoint")
        if budget.simulated != self.simulated:
            raise ValueError("client transport and call budget modes differ")
        if not self.simulated and budget.price_per_call_usd < REQUEST_PRICE_USD:
            raise ValueError("collection budget must reserve Search/Fetch call price")
        attempts: list[Attempt] = []
        for index in range(self.max_attempts):
            if time.monotonic() >= deadline:
                raise RequestFailure("deadline_exceeded", attempts, retryable=True)
            try:
                reservation_id = budget.reserve(kind=kind)
            except RequestFailure as error:
                raise RequestFailure(error.code, attempts) from None
            semaphore = self.gate.enter(target_host)
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RequestFailure("deadline_exceeded", attempts, retryable=True)
                response = self.http.post(f"/v1/tools/{kind}", json=payload,
                                          timeout=min(self.http.timeout.connect, remaining))
            except (httpx.TimeoutException, httpx.TransportError) as error:
                code = "timeout" if isinstance(error, httpx.TimeoutException) else "transport_error"
                attempts.append(Attempt(kind, None, code, False, 0, 0, 0, reservation_id))
                retryable = True
            else:
                status = response.status_code
                if status == 200:
                    try:
                        data = response.json()
                    except ValueError:
                        attempts.append(Attempt(kind, status, "invalid_json", False, 0, 0, 0,
                                                reservation_id))
                        raise RequestFailure("invalid_json", attempts) from None
                    if not isinstance(data, dict):
                        attempts.append(Attempt(kind, status, "invalid_shape", False, 0, 0, 0,
                                                reservation_id))
                        raise RequestFailure("invalid_shape", attempts)
                    count = len(data.get("results", [])) if kind == "search" and isinstance(data.get("results"), list) else 0
                    chars = len(data.get("content", "")) if kind == "fetch" and isinstance(data.get("content"), str) else 0
                    billable = count > 0 if kind == "search" else chars > 0
                    attempts.append(Attempt(kind, status, None, billable, count, chars,
                                            REQUEST_PRICE_USD if billable else 0, reservation_id))
                    if kind == "search" and not isinstance(data.get("results"), list):
                        raise RequestFailure("invalid_shape", attempts)
                    if kind == "fetch" and not isinstance(data.get("content"), str):
                        raise RequestFailure("invalid_shape", attempts)
                    return data, attempts
                retryable = status in {408, 429} or status >= 500
                code = f"http_{status}"
                attempts.append(Attempt(kind, status, code, False, 0, 0, 0, reservation_id))
                if not retryable:
                    raise RequestFailure(code, attempts)
            finally:
                semaphore.release()
            if index + 1 < self.max_attempts:
                delay = min(self.backoff * 2**index, max(0, deadline - time.monotonic()))
                if delay:
                    time.sleep(delay)
        raise RequestFailure(attempts[-1].error_code or "retry_exhausted", attempts, retryable=retryable)


class CollectionLedger:
    def __init__(self, store: DataStore):
        self.store = store
        self.db = store.connection
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS collection_jobs (
                seed_id TEXT PRIMARY KEY, dish_name TEXT NOT NULL, mode TEXT NOT NULL,
                status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS collection_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, seed_id TEXT NOT NULL, mode TEXT NOT NULL,
                kind TEXT NOT NULL, target_url TEXT, status_code INTEGER, error_code TEXT,
                billable INTEGER NOT NULL, result_count INTEGER NOT NULL, content_chars INTEGER NOT NULL,
                estimated_cost_usd REAL NOT NULL, actual_cost_usd REAL,
                attempted_at TEXT NOT NULL, reservation_id TEXT
            );
            CREATE TABLE IF NOT EXISTS collection_outcomes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, seed_id TEXT NOT NULL, mode TEXT NOT NULL,
                target_url TEXT, source_id TEXT, outcome TEXT NOT NULL, detail TEXT,
                recorded_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS collection_search_cache (
                seed_id TEXT NOT NULL, mode TEXT NOT NULL, dish_name TEXT NOT NULL,
                results_json TEXT NOT NULL, cached_at TEXT NOT NULL,
                PRIMARY KEY (seed_id, mode)
            );
        """)
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(collection_attempts)")}
        if "reservation_id" not in columns:
            self.db.execute("ALTER TABLE collection_attempts ADD COLUMN reservation_id TEXT")

    def recover_running(self) -> int:
        with self.db:
            result = self.db.execute(
                "UPDATE collection_jobs SET status='retryable',last_error='interrupted',updated_at=? "
                "WHERE status='running'", (datetime.now(timezone.utc).isoformat(),),
            )
        return result.rowcount

    def start(self, seed_id: str, name: str, mode: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.db:
            self.db.execute(
                "INSERT INTO collection_jobs VALUES (?,?,?,'running',1,NULL,?) "
                "ON CONFLICT(seed_id) DO UPDATE SET status='running',attempts=attempts+1,updated_at=excluded.updated_at",
                (seed_id, name, mode, now),
            )

    def finish(self, seed_id: str, status: str, error: str | None = None) -> None:
        with self.db:
            self.db.execute(
                "UPDATE collection_jobs SET status=?,last_error=?,updated_at=? WHERE seed_id=?",
                (status, error, datetime.now(timezone.utc).isoformat(), seed_id),
            )

    def attempts(self, seed_id: str, mode: str, target_url: str | None,
                 items: list[Attempt]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.db:
            self.db.executemany(
                "INSERT INTO collection_attempts "
                "(seed_id,mode,kind,target_url,status_code,error_code,billable,result_count,"
                "content_chars,estimated_cost_usd,actual_cost_usd,attempted_at,reservation_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,NULL,?,?)",
                [(seed_id, mode, item.kind, target_url, item.status_code, item.error_code,
                  int(item.billable), item.result_count, item.content_chars,
                  item.estimated_cost_usd, now, item.reservation_id) for item in items],
            )

    def outcome(self, seed_id: str, mode: str, url: str | None, source_id: str | None,
                outcome: str, detail: str | None = None) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO collection_outcomes "
                "(seed_id,mode,target_url,source_id,outcome,detail,recorded_at) VALUES (?,?,?,?,?,?,?)",
                (seed_id, mode, url, source_id, outcome, detail, datetime.now(timezone.utc).isoformat()),
            )

    def cached(self, url: str):
        return self.db.execute(
            "SELECT source_id,raw_text,content_hash FROM sources WHERE url=? "
            "ORDER BY version DESC LIMIT 1", (url,),
        ).fetchone()

    def cached_search(self, seed_id: str, mode: str, dish_name: str) -> dict | None:
        row = self.db.execute(
            "SELECT results_json,dish_name FROM collection_search_cache WHERE seed_id=? AND mode=?",
            (seed_id, mode),
        ).fetchone()
        if row is None:
            return None
        if row["dish_name"] != dish_name:
            raise ValueError("seed ID cannot be reused with a different dish name")
        return {"results": json.loads(row["results_json"])}

    def save_search(self, seed_id: str, mode: str, dish_name: str, results: list) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO collection_search_cache VALUES (?,?,?,?,?)",
                (seed_id, mode, dish_name, json.dumps(results, ensure_ascii=False),
                 datetime.now(timezone.utc).isoformat()),
            )

    def completed(self, seed_id: str, mode: str) -> list[str]:
        job = self.db.execute(
            "SELECT status,mode FROM collection_jobs WHERE seed_id=?", (seed_id,),
        ).fetchone()
        if job is None or job["status"] != "succeeded" or job["mode"] != mode:
            return []
        rows = self.db.execute(
            "SELECT DISTINCT source_id FROM collection_outcomes "
            "WHERE seed_id=? AND mode=? AND source_id IS NOT NULL AND outcome IN "
            "('search_content','fetch_content','cache_hit','simulated')",
            (seed_id, mode),
        ).fetchall()
        return [row["source_id"] for row in rows]


class Collector:
    def __init__(self, store: DataStore, client: DeepSeekClient, budget: CallBudget,
                 license_basis: str, deadline_seconds: float = 120):
        if not license_basis.strip() or license_basis.lower().strip() in {"unknown", "tbd", "unchecked"}:
            raise ValueError("verified license basis is required before collection")
        if deadline_seconds <= 0:
            raise ValueError("deadline must be positive")
        self.store = store
        self.client = client
        self.budget = budget
        if client.simulated != budget.simulated:
            raise ValueError("client transport and call budget modes differ")
        self.ledger = CollectionLedger(store)
        self.license_basis = license_basis
        self.deadline_seconds = deadline_seconds
        self.mode = "SIMULATED" if client.simulated else "DEEPSEEK"

    def collect(self, seed_id: str, dish_name: str, desired: int = 2) -> dict:
        if desired not in {2, 3} or not dish_name.strip():
            raise ValueError("collect requires a dish name and 2–3 desired sources")
        cached_search = self.ledger.cached_search(seed_id, self.mode, dish_name)
        completed = self.ledger.completed(seed_id, self.mode)
        if len(completed) >= desired:
            return {"seed_id": seed_id, "mode": self.mode, "status": "succeeded",
                    "source_ids": completed[:desired], "source_count": desired,
                    "paid_calls": 0, "cache_hit": True}
        self.ledger.start(seed_id, dish_name, self.mode)
        deadline = time.monotonic() + self.deadline_seconds
        found: list[str] = []
        seen_urls: set[str] = set()
        seen_hashes: set[str] = set()
        transient_fetch_failure = False
        try:
            data = cached_search
            if data is None:
                data, attempts = self.client.request(
                    "search", {"query": f"{dish_name} 做法 食材 步骤", "count": 10,
                               "need_content": True}, self.budget, deadline,
                )
                self.ledger.attempts(seed_id, self.mode, None, attempts)
                self.ledger.save_search(seed_id, self.mode, dish_name, data["results"])
            for item in data["results"]:
                if len(found) >= desired or time.monotonic() >= deadline:
                    break
                if not isinstance(item, dict):
                    self.ledger.outcome(seed_id, self.mode, None, None, "rejected", "invalid_result")
                    continue
                try:
                    url = safe_source_url(item.get("url", ""))
                except ValueError:
                    self.ledger.outcome(seed_id, self.mode, None, None, "rejected", "unsafe_url")
                    continue
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                cached = self.ledger.cached(url) if self.mode != "SIMULATED" else None
                if cached is not None:
                    content = cached["raw_text"]
                    source_id = cached["source_id"]
                    outcome = "cache_hit"
                else:
                    content = item.get("content")
                    try:
                        content = full_recipe_text(content)
                        outcome = "search_content"
                    except ValueError:
                        try:
                            fetched, fetch_attempts = self.client.request(
                                "fetch", {"url": url}, self.budget, deadline,
                                target_host=urlsplit(url).hostname or "",
                            )
                            self.ledger.attempts(seed_id, self.mode, url, fetch_attempts)
                            final_url = fetched.get("url", url)
                            if safe_source_url(final_url) != url:
                                raise ValueError("redirected_source_url")
                            content = full_recipe_text(fetched.get("content"))
                            outcome = "fetch_content"
                        except RequestFailure as error:
                            self.ledger.attempts(seed_id, self.mode, url, error.attempts)
                            self.ledger.outcome(seed_id, self.mode, url, None, "rejected", error.code)
                            transient_fetch_failure |= error.retryable
                            continue
                        except ValueError as error:
                            self.ledger.outcome(seed_id, self.mode, url, None, "rejected", str(error))
                            continue
                    source_id = "url-" + hashlib.sha256(url.encode()).hexdigest()[:24]
                digest = hashlib.sha256(content.encode()).hexdigest()
                if digest in seen_hashes:
                    self.ledger.outcome(seed_id, self.mode, url, source_id, "rejected", "duplicate_content")
                    continue
                seen_hashes.add(digest)
                if self.mode != "SIMULATED" and cached is None:
                    source = SourceInput(
                        source_id=source_id, family_id=source_id, url=url,
                        fetched_at=datetime.now(timezone.utc), license_basis=self.license_basis,
                        raw_text=content,
                    )
                    version, created = self.store.import_source(source)
                    self.store.create_task(source_id, version, TaskMode.RETRIEVE_BY_NAME, "t05-1.0")
                    if not created:
                        outcome = "cache_hit"
                found.append(source_id)
                self.ledger.outcome(seed_id, self.mode, url, source_id,
                                    "simulated" if self.mode == "SIMULATED" else outcome)
            status = ("succeeded" if len(found) >= desired else
                      "retryable" if transient_fetch_failure else "insufficient")
            self.ledger.finish(seed_id, status, None if status == "succeeded" else "fewer_than_two_sources")
            return {"seed_id": seed_id, "mode": self.mode, "status": status,
                    "source_ids": found, "source_count": len(found),
                    "paid_calls": 0 if self.mode == "SIMULATED" else self.budget.calls}
        except RequestFailure as error:
            self.ledger.attempts(seed_id, self.mode, None, error.attempts)
            self.ledger.finish(seed_id, "retryable" if error.retryable else "failed", error.code)
            return {"seed_id": seed_id, "mode": self.mode, "status": "retryable" if error.retryable else "failed",
                    "source_ids": found, "source_count": len(found), "error": error.code,
                    "paid_calls": 0 if self.mode == "SIMULATED" else self.budget.calls}


def import_manifest(store: DataStore, path: Path) -> dict:
    """Import independently obtained public-license originals, with verified hashes."""
    ledger = CollectionLedger(store)
    imported = 0
    errors = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or not all(row.get(key) for key in (
                "url", "fetched_at", "content_hash", "license_basis", "raw_text",
            )):
                raise ValueError("missing provenance field")
            url = safe_source_url(row["url"])
            text = full_recipe_text(row["raw_text"])
            digest = hashlib.sha256(text.encode()).hexdigest()
            if digest != row["content_hash"]:
                raise ValueError("content hash mismatch")
            if not isinstance(row["license_basis"], str) or row["license_basis"].lower().strip() in {
                "unknown", "tbd", "unchecked",
            }:
                raise ValueError("license basis unresolved")
            if not isinstance(row["fetched_at"], str):
                raise ValueError("fetched_at must be an ISO-8601 string")
            fetched_at = datetime.fromisoformat(row["fetched_at"].replace("Z", "+00:00"))
            if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
                raise ValueError("fetched_at must include UTC offset")
            source_id = row.get("source_id") or "url-" + hashlib.sha256(url.encode()).hexdigest()[:24]
            family_id = row.get("family_id") or source_id
            source = SourceInput(
                source_id=source_id, family_id=family_id, url=url,
                fetched_at=fetched_at.astimezone(timezone.utc),
                license_basis=row["license_basis"], raw_text=text,
            )
            version, created = store.import_source(source)
            store.create_task(source_id, version, TaskMode.RETRIEVE_BY_NAME, "t05-import-1.0")
            ledger.outcome(source_id, "IMPORT", url, source_id,
                           "imported" if created else "cache_hit")
            imported += int(created)
        except (ValueError, KeyError, TypeError) as error:
            errors.append({"line": number, "error": str(error)})
    return {"mode": "IMPORT", "imported": imported, "errors": errors,
            "deepseek_calls": 0}
