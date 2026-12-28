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
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit
from uuid import uuid4

import httpx
from pydantic import ValidationError

from .contract import TaskMode
from .data_store import DataStore, SourceInput

API_ORIGIN = "https://api.deepseek.com"
REQUEST_PRICE_USD = 0.00075
PROSE_IMPORT_PIPELINE = "t05-prose-import-1.0"
ACTION_WORDS = ("加入", "放入", "翻炒", "煮", "蒸", "烤", "搅拌", "切", "焖", "炖", "腌", "煎")
LOGIN_WORDS = ("登录后可见", "请先登录", "扫码登录", "注册后查看", "登录查看全文")
SENSITIVE_QUERY = ("token", "key", "secret", "password", "credential", "auth", "session")
STRUCTURED_INGREDIENTS = re.compile(r"(?m)^[ \t]*(?:主料|配料)[ \t]*[：:][ \t]*(\S[^\n]*)$")
INGREDIENT_PLACEHOLDER = re.compile(r"^(?:待补充|待更新|暂无|未提供|点击|查看|详见|无内容)")
WIKI_STEP = re.compile(r"^[ \t]*#(?!#)[ \t]*\S")
NUMBERED_STEP = re.compile(r"^[ \t]*\d+[.、)][ \t]+\S")
NAVIGATION_WORDS = ("分类", "收藏", "栏目", "导航", "目录", "跳转", "点击", "查看", "浏览", "链接", "页面", "文章")
KNOWN_PUBLISHER_HOSTS = {
    "meishichina.com": "meishichina.com",
    "www.meishichina.com": "meishichina.com",
    "home.meishichina.com": "meishichina.com",
    "m.meishichina.com": "meishichina.com",
}


def publisher_identity(url: str) -> tuple[str, str]:
    """Use verified platform aliases; otherwise retain the exact host as provisional evidence."""
    host = urlsplit(url).hostname
    if not host:
        raise ValueError("source URL has no publisher host")
    host = host.lower().rstrip(".")
    if host in KNOWN_PUBLISHER_HOSTS:
        return KNOWN_PUBLISHER_HOSTS[host], "explicit_platform_alias"
    return host, "host_only_unverified"
MARKDOWN_HEADING = re.compile(r"^[ \t]*(#{1,4})[ \t]+(.+?)\s*$")
MARKDOWN_INGREDIENT_TITLE = re.compile(
    r"(?:(?:必备|所需|准备)?(?:食材|材料|用料|原料)(?:明细|清单|和工具|及用量|准备)?|主料|配料)"
)
INGREDIENT_LIST = re.compile(r"^[ \t]*[-*+][ \t]+(.+)$")
INGREDIENT_PLACEHOLDER_LINE = re.compile(r"^(?:待补充|待更新|暂无|未提供|无|無|点击|查看|详见)")


def _ingredient_content_line(line: str) -> bool:
    """Count visible material rows, never a table header or later cooking prose."""
    line = line.strip()
    if not line or line.startswith("![") or any(word in line for word in NAVIGATION_WORDS):
        return False
    if line.startswith("|"):
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 2 or not re.search(r"[\u4e00-\u9fff]", cells[0]):
            return False
        if cells[0] in {"食材", "材料", "用料", "原料", "名称", "名称/规格"}:
            return False
        return not INGREDIENT_PLACEHOLDER_LINE.match(cells[0]) and bool(cells[1]) and not re.fullmatch(
            r"[:\-\s]+", cells[1]
        )
    listed = INGREDIENT_LIST.fullmatch(line)
    value = listed.group(1).strip() if listed else line
    if INGREDIENT_PLACEHOLDER_LINE.match(value):
        return False
    if not re.search(r"[\u4e00-\u9fff]", value):
        return False
    return listed is not None or bool(re.search(r"\d|少许|適量|适量|一[块個个]|两[朵块個个]", value))


def _empty_markdown_ingredients(text: str) -> bool:
    lines = text.splitlines()
    headings = [(index, len(match.group(1)), match.group(2))
                for index, line in enumerate(lines) if (match := MARKDOWN_HEADING.match(line))]
    for index, level, title in headings:
        if not MARKDOWN_INGREDIENT_TITLE.fullmatch(title.strip()):
            continue
        end = next((later for later, depth, _ in headings if later > index and depth <= level),
                   len(lines))
        if not any(_ingredient_content_line(line) for line in lines[index + 1:end]
                   if not MARKDOWN_HEADING.match(line)):
            return True
    return False


def _cooking_step_line(line: str, marker: re.Pattern[str]) -> bool:
    return (marker.match(line) is not None and
            not any(word in line for word in NAVIGATION_WORDS) and
            any(word in line for word in ACTION_WORDS))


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
    if _empty_markdown_ingredients(text):
        raise ValueError("missing_ingredients_section")
    named_ingredients = any(word in text for word in ("食材", "材料", "用料", "原料"))
    if not named_ingredients:
        fields = [match.group(1).strip() for match in STRUCTURED_INGREDIENTS.finditer(text)]
        if not any(value and not INGREDIENT_PLACEHOLDER.match(value) for value in fields):
            raise ValueError("missing_ingredients_section")
    numbered_steps = re.findall(r"(?m)^\s*\d+[.、)]\s+\S", text)
    has_markdown_steps = bool(re.search(r"(?m)^#{1,4}\s*(?:操作|做法|步骤)\s*$", text))
    if not named_ingredients:
        lines = text.splitlines()
        wiki_steps = [_cooking_step_line(line, WIKI_STEP) for line in lines]
        markdown_steps = [_cooking_step_line(line, NUMBERED_STEP) for line in lines]
        if (not any(first and second for first, second in zip(wiki_steps, wiki_steps[1:])) and
                not (has_markdown_steps and any(first and second for first, second in
                    zip(markdown_steps, markdown_steps[1:])))):
            raise ValueError("missing_cooking_steps")
    if sum(text.count(word) for word in ACTION_WORDS) < 2 and not (
        has_markdown_steps and len(numbered_steps) >= 2
    ):
        raise ValueError("missing_cooking_steps")
    return content


def _prose_recipe_text(url: str, content: object, evidence: object) -> str:
    """Check an offline operator's annotations against one pinned source section."""
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "zh.wikisource.org" or
            parsed.path != "/w/index.php" or not re.fullmatch(r"oldid=[1-9][0-9]*", parsed.query)):
        raise ValueError("prose import requires a pinned Chinese Wikisource revision")
    if (not isinstance(content, str) or not 80 <= len(content.strip()) <= 20000 or
            any(word in content for word in LOGIN_WORDS)):
        raise ValueError("invalid prose recipe body")
    heading = re.match(r"\A===([^=\n]+)===\r?\n", content)
    if (not heading or unquote(parsed.fragment) != heading.group(1) or
            re.search(r"(?m)^=+[^=\n]+=+ *$", content[heading.end():])):
        raise ValueError("prose import requires a matching single source section")
    if not isinstance(evidence, dict) or evidence.keys() != {"ingredients", "steps"}:
        raise ValueError("invalid prose evidence")

    for kind, spans in evidence.items():
        if not isinstance(spans, list) or len(spans) < 2:
            raise ValueError("prose evidence requires at least two ingredients and two steps")
        end = heading.end()
        quotes = set()
        for span in spans:
            if not isinstance(span, dict) or span.keys() != {"start", "text"}:
                raise ValueError("invalid prose evidence span")
            start, quote = span["start"], span["text"]
            if (type(start) is not int or start < end or not isinstance(quote, str) or
                    len(quote) > 160 or quote != quote.strip() or "\n" in quote or "\r" in quote or
                    not re.search(r"[\u4e00-\u9fff]", quote) or
                    content[start:start + len(quote)] != quote or quote in quotes or
                    INGREDIENT_PLACEHOLDER_LINE.match(quote) or
                    any(word in quote for word in NAVIGATION_WORDS)):
                raise ValueError("prose evidence is not a distinct ordered source span")
            if kind == "steps" and not any(
                word in quote for word in (*ACTION_WORDS, "浸", "搓", "加", "拌", "燉", "燒", "炙")
            ):
                raise ValueError("prose step evidence lacks a cooking action")
            quotes.add(quote)
            end = start + len(quote)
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
        with self.store.atomic_write():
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
        with self.store.atomic_write():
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

    def completed_groups(self, seed_id: str, mode: str) -> list[dict]:
        job = self.db.execute(
            "SELECT status,mode FROM collection_jobs WHERE seed_id=?", (seed_id,),
        ).fetchone()
        if job is None or job["status"] != "succeeded" or job["mode"] != mode:
            return []
        rows = self.db.execute(
            "SELECT source_id,target_url FROM collection_outcomes "
            "WHERE seed_id=? AND mode=? AND source_id IS NOT NULL AND outcome IN "
            "('search_content','fetch_content','cache_hit','simulated') ORDER BY id",
            (seed_id, mode),
        ).fetchall()
        groups = []
        seen_publishers = set()
        for row in rows:
            try:
                publisher, basis = publisher_identity(row["target_url"])
            except (TypeError, ValueError):
                continue  # An old outcome without a source URL cannot establish a publisher.
            if publisher in seen_publishers:
                continue
            seen_publishers.add(publisher)
            groups.append({"source_id": row["source_id"], "publisher_key": publisher,
                           "basis": basis})
        return groups

    def completed(self, seed_id: str, mode: str) -> list[str]:
        return [row["source_id"] for row in self.completed_groups(seed_id, mode)]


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
        _require_collection_database(store, prose=False)
        self.ledger = CollectionLedger(store)
        self.license_basis = license_basis
        self.deadline_seconds = deadline_seconds
        self.mode = "SIMULATED" if client.simulated else "DEEPSEEK"

    def collect(self, seed_id: str, dish_name: str, desired: int = 2) -> dict:
        if desired not in {2, 3} or not dish_name.strip():
            raise ValueError("collect requires a dish name and 2–3 desired sources")
        with self.store.atomic_write():
            _require_collection_database(self.store, prose=False)
            cached_search = self.ledger.cached_search(seed_id, self.mode, dish_name)
            completed_groups = self.ledger.completed_groups(seed_id, self.mode)
            if len(completed_groups) >= desired:
                return {"seed_id": seed_id, "mode": self.mode, "status": "succeeded",
                        "source_ids": [row["source_id"] for row in completed_groups[:desired]],
                        "source_count": desired, "publisher_groups": completed_groups[:desired],
                        "paid_calls": 0, "cache_hit": True}
            recounting_legacy_success = bool(completed_groups)
            self.ledger.start(seed_id, dish_name, self.mode)
        deadline = time.monotonic() + self.deadline_seconds
        found: list[str] = []
        publisher_groups: list[dict] = []
        seen_publishers: set[str] = set()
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
                publisher, basis = publisher_identity(url)
                if publisher in seen_publishers:
                    self.ledger.outcome(seed_id, self.mode, url, None, "rejected", "same_publisher")
                    continue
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
                seen_publishers.add(publisher)
                publisher_groups.append({"source_id": source_id, "publisher_key": publisher,
                                         "basis": basis})
                self.ledger.outcome(seed_id, self.mode, url, source_id,
                                    "simulated" if self.mode == "SIMULATED" else outcome)
            status = ("succeeded" if len(found) >= desired else
                      "retryable" if transient_fetch_failure else "insufficient")
            self.ledger.finish(seed_id, status, None if status == "succeeded" else "fewer_than_two_sources")
            return {"seed_id": seed_id, "mode": self.mode, "status": status,
                    "source_ids": found, "source_count": len(found),
                    "publisher_groups": publisher_groups,
                    "recounted_legacy_success": recounting_legacy_success,
                    "paid_calls": 0 if self.mode == "SIMULATED" else self.budget.calls}
        except RequestFailure as error:
            self.ledger.attempts(seed_id, self.mode, None, error.attempts)
            self.ledger.finish(seed_id, "retryable" if error.retryable else "failed", error.code)
            return {"seed_id": seed_id, "mode": self.mode, "status": "retryable" if error.retryable else "failed",
                    "source_ids": found, "source_count": len(found),
                    "publisher_groups": publisher_groups, "error": error.code,
                    "recounted_legacy_success": recounting_legacy_success,
                    "paid_calls": 0 if self.mode == "SIMULATED" else self.budget.calls}


def _require_collection_database(store: DataStore, *, prose: bool) -> None:
    """Keep the opt-in offline candidate database apart from regular collection."""
    db = store.connection
    if not prose:
        if db.execute("SELECT 1 FROM tasks WHERE pipeline_version=? LIMIT 1",
                      (PROSE_IMPORT_PIPELINE,)).fetchone():
            raise ValueError("use a different database for regular collection")
        return
    if (db.execute(
        "SELECT 1 FROM sources s WHERE NOT EXISTS (SELECT 1 FROM tasks t "
        "WHERE t.source_id=s.source_id AND t.source_version=s.version AND t.pipeline_version=?) LIMIT 1",
        (PROSE_IMPORT_PIPELINE,),
    ).fetchone() or db.execute("SELECT 1 FROM collection_jobs LIMIT 1").fetchone()):
        raise ValueError("prose import requires an isolated candidate database")


def import_manifest(store: DataStore, path: Path, *, prose: bool = False) -> dict:
    """Import licensed originals, or opt in to isolated offline prose candidates."""
    ledger = CollectionLedger(store)
    _require_collection_database(store, prose=prose)
    mode = "IMPORT_PROSE" if prose else "IMPORT"
    pipeline = PROSE_IMPORT_PIPELINE if prose else "t05-import-1.0"
    manifest = path.read_bytes()
    manifest_digest = hashlib.sha256(manifest).hexdigest() if prose else None
    imported = 0
    errors = []
    for number, line in enumerate(manifest.decode("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or not all(row.get(key) for key in (
                "url", "fetched_at", "content_hash", "license_basis", "raw_text",
            )):
                raise ValueError("missing provenance field")
            url = safe_source_url(row["url"])
            if prose:
                if row.get("training_eligible") is not False:
                    raise ValueError("prose import requires training_eligible=false")
                text = _prose_recipe_text(row["url"], row["raw_text"], row.get("prose_evidence"))
                url = row["url"]
            else:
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
            with store.atomic_write():
                _require_collection_database(store, prose=prose)
                version, created = store.import_source(source)
                store.create_task(source_id, version, TaskMode.RETRIEVE_BY_NAME, pipeline)
                ledger.outcome(source_id, mode, url, source_id,
                               "imported" if created else "cache_hit", manifest_digest)
            imported += int(created)
        except (ValueError, KeyError, TypeError) as error:
            detail = "invalid prose source metadata" if prose and isinstance(error, ValidationError) else str(error)
            errors.append({"line": number, "error": detail})
    result = {"mode": mode, "imported": imported, "errors": errors, "deepseek_calls": 0}
    if prose:
        result["manifest_sha256"] = manifest_digest
    return result
