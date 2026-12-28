"""Offline reconciliation of T05/T08 attempts and persistent T19 reservations."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sqlite3
import tempfile
from datetime import date
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

from service.completion_json import strict_completion_json

from .teacher_line_evidence import (
    require_coupled_fields,
    require_evidence_arrays,
    resolve_line_evidence,
)

LEDGER_VERSION = "t19-cost-ledger-1.1"
RESERVATION_KINDS = frozenset({"generic", "search", "fetch", "initial", "repair", "training"})


def _decimal(value: object, name: str, *, positive: bool = False) -> Decimal:
    if type(value) not in (int, float, str) or isinstance(value, str) and not value:
        raise ValueError(f"{name} must be a finite number")
    try:
        number = Decimal(str(value))
    except Exception as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not number.is_finite() or number < 0 or positive and number == 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return number


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode()


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8",
                                     delete=False) as handle:
        json.dump(value, handle, ensure_ascii=False, sort_keys=True, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
        temporary = Path(handle.name)
    os.replace(temporary, path)


def _dated_rate(card: dict, name: str, *, unit: str) -> Decimal:
    if card.get("version") != "t19-rate-card-1" or card.get("currency") != "USD":
        raise ValueError("rate card needs version and USD currency")
    try:
        date.fromisoformat(card["effective_date"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("rate card needs an effective date") from error
    row = card.get("rates", {}).get(name)
    if not isinstance(row, dict) or row.get("unit") != unit:
        raise ValueError(f"missing dated {name} rate per {unit}")
    return _decimal(row.get("usd"), name)


def _rows(db: sqlite3.Connection, table: str, columns: str) -> list[dict]:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                      (table,)).fetchone():
        return []
    db.row_factory = sqlite3.Row
    return [dict(row) for row in db.execute(f"SELECT {columns} FROM {table} ORDER BY id")]


def _answer_matches(row: dict, label: dict, raw_text: str | None) -> bool:
    answer = row.get("answer_content")
    if not isinstance(answer, str) or _sha(answer.encode()) != row["answer_sha256"]:
        return False
    try:
        parsed = strict_completion_json(answer)
        if label.get("evidence_protocol") == "line_quote_v1":
            if (row.get("prompt_version") not in {
                    "t08-1.2-line", "t08-1.3-line-schema", "t08-1.4-line-evidence",
                    "t08-1.5-line-coupled", "t08-1.6-line-duration-guide"} or
                    not isinstance(raw_text, str) or _sha(raw_text.encode()) != row["raw_hash"]):
                return False
            if row["prompt_version"] in {"t08-1.5-line-coupled",
                                         "t08-1.6-line-duration-guide"}:
                require_coupled_fields(parsed, row["route"])
            elif row["prompt_version"] == "t08-1.4-line-evidence":
                require_evidence_arrays(parsed, row["route"])
            parsed = resolve_line_evidence(parsed, raw_text)
        elif (label.get("evidence_protocol") is not None or
              row.get("prompt_version") in {
                  "t08-1.2-line", "t08-1.3-line-schema", "t08-1.4-line-evidence",
                  "t08-1.5-line-coupled", "t08-1.6-line-duration-guide"}):
            return False
        return parsed == label.get("output")
    except (TypeError, ValueError, RecursionError):
        return False


def reconcile(database: Path, rate_card: Path, invoices: Path | None = None,
              budget_state: Path | None = None) -> dict:
    """Read one SQLite snapshot. Invoice rows bind table, attempt ID and USD amount."""
    card_bytes = rate_card.read_bytes()
    card = json.loads(card_bytes)
    search_price = _dated_rate(card, "search", unit="call")
    fetch_price = _dated_rate(card, "fetch", unit="call")
    input_price = _dated_rate(card, "teacher_input", unit="million_tokens")
    output_price = _dated_rate(card, "teacher_output", unit="million_tokens")
    invoice_bytes = invoices.read_bytes() if invoices else b"[]"
    budget_bytes = budget_state.read_bytes() if budget_state else None
    budget = json.loads(budget_bytes) if budget_bytes is not None else None
    if budget is not None and (budget.get("version") != LEDGER_VERSION or
                               not isinstance(budget.get("reservations"), dict)):
        raise ValueError("T19 reservation state version or rows invalid")
    invoice_rows = json.loads(invoice_bytes)
    if not isinstance(invoice_rows, list):
        raise ValueError("invoice evidence must be a list")
    invoice_map = {}
    for item in invoice_rows:
        if (not isinstance(item, dict) or item.get("table") not in
                ("collection_attempts", "teacher_attempts") or
                type(item.get("attempt_id")) is not int or item["attempt_id"] < 1 or
                not isinstance(item.get("invoice_id"), str) or not item["invoice_id"].strip() or
                item.get("currency") != "USD"):
            raise ValueError("invoice row needs attempt ID, invoice ID and USD currency")
        key = (item["table"], item["attempt_id"])
        if key in invoice_map:
            raise ValueError("duplicate invoice attempt binding")
        invoice_map[key] = _decimal(item.get("actual_usd"), "actual_usd")
    db = sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True)
    try:
        db.execute("BEGIN")
        collection = _rows(db, "collection_attempts", "*")
        teacher = _rows(db, "teacher_attempts", "*")
        outcomes = _rows(db, "collection_outcomes", "id,seed_id,mode,source_id,outcome,detail")
        stages = ([dict(row) for row in db.execute(
            "SELECT task_id,status,payload_json FROM stages WHERE layer='labeled' ORDER BY task_id")]
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='stages'").fetchone() else [])
        sources = ([(row[0], row[1], row[2]) for row in db.execute(
            "SELECT source_id,version,content_hash FROM sources ORDER BY source_id,version")]
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='sources'").fetchone() else [])
        source_columns = ({row[1] for row in db.execute("PRAGMA table_info(sources)")}
                          if sources else set())
        raw_sources = ({(row[0], row[1]): row[2] for row in db.execute(
            "SELECT source_id,version,raw_text FROM sources")}
            if "raw_text" in source_columns else {})
        line_attestations = {}
        for stage in stages:
            if stage["status"] != "succeeded" or stage["payload_json"] is None:
                continue
            payload = json.loads(stage["payload_json"])
            label = payload.get("label") if isinstance(payload, dict) else None
            if not isinstance(label, dict) or label.get("evidence_protocol") != "line_quote_v1":
                continue
            if "raw_text" not in source_columns:
                line_attestations[stage["task_id"]] = False
                continue
            # T10's already versioned LIVE attempt verifier checks prompt/model/usage
            # and replays the raw answer. Import here to keep ledger import acyclic.
            from .gold_review import SourceRef, _live_attempt_matches

            try:
                ref = SourceRef(source_id=label["source_id"],
                                source_version=label["source_version"],
                                raw_hash=label["raw_hash"], clean_hash=label["clean_hash"],
                                family_id="ledger-snapshot", mode="retrieve_by_name")
                line_attestations[stage["task_id"]] = _live_attempt_matches(
                    db, stage["task_id"], ref, label)
            except (KeyError, TypeError, ValueError):
                line_attestations[stage["task_id"]] = False
        db.commit()
    finally:
        db.close()
    snapshot = {"collection_attempts": collection, "teacher_attempts": teacher,
                "collection_outcomes": outcomes, "sources": sources, "labeled_stages": stages}
    source_hashes = {(source_id, version): content_hash
                     for source_id, version, content_hash in sources}
    candidates = {}
    for stage in stages:
        if stage["status"] != "succeeded" or stage["payload_json"] is None:
            continue
        payload = json.loads(stage["payload_json"])
        label = payload.get("label") if isinstance(payload, dict) else None
        if (isinstance(label, dict) and label.get("candidate_version") == "t08-1.0" and
                label.get("status") == "pending_t09_t10_review" and
                label.get("provider_mode") == "LIVE" and
                isinstance(label.get("attempt_ids"), list)):
            candidates[stage["task_id"]] = label
    lines = []
    for row in collection:
        key = ("collection_attempts", row["id"])
        if row["mode"] not in ("LIVE", "SIMULATED", "IMPORT") or row["kind"] not in (
                "search", "fetch") or row["billable"] not in (0, 1):
            raise ValueError("invalid collection attempt mode, kind or billable flag")
        live = row["mode"] == "LIVE"
        estimated = _decimal(row["estimated_cost_usd"], "collection estimate")
        recorded = (None if row["actual_cost_usd"] is None else
                    _decimal(row["actual_cost_usd"], "collection actual"))
        invoice = invoice_map.pop(key, None)
        if recorded is not None and invoice is not None and recorded != invoice:
            raise ValueError("collection actual differs from invoice binding")
        actual = invoice if invoice is not None else recorded
        if not live and (actual is not None or row["billable"]):
            raise ValueError("non-live collection attempt cannot be billable")
        tariff = (search_price if row["kind"] == "search" else fetch_price)
        lines.append({"attempt_key": f"collection:{row['id']}", "kind": row["kind"],
                      "reservation_id": row.get("reservation_id"),
                      "identity": {"seed_id": row["seed_id"], "target_url": row["target_url"]},
                      "status": "success" if row["status_code"] == 200 else "failed",
                      "mode": row["mode"], "billable": bool(row["billable"]),
                      "estimated_usd": str(estimated),
                      "tariff_usd": str(tariff if live and row["billable"] else Decimal(0)),
                      "invoice_verified_usd": str(invoice) if invoice is not None else None,
                      "recorded_actual_usd": str(actual) if actual is not None else None,
                      "unknown_actual": live and bool(row["billable"]) and invoice is None})
    for row in teacher:
        key = ("teacher_attempts", row["id"])
        if (source_hashes and
                source_hashes.get((row["source_id"], row["source_version"])) != row["raw_hash"]):
            raise ValueError("teacher attempt raw hash differs from source snapshot")
        if row.get("transport_mode") not in ("LIVE", "SIMULATED"):
            raise ValueError("teacher attempt has unknown historical transport mode")
        live = row["transport_mode"] == "LIVE"
        provider = row["provider"]
        if provider not in ("deepseek", "local", "ollama"):
            raise ValueError("unknown teacher provider")
        api_live = live and provider == "deepseek"
        if api_live and (card.get("teacher_provider") != provider or
                         card.get("teacher_model") != row["model"]):
            raise ValueError("dated teacher rate card does not bind actual provider/model")
        usage = json.loads(row["usage_json"]) if row["usage_json"] else None
        if usage is not None and (not isinstance(usage, dict) or
                                  set(usage) != {"prompt_tokens", "completion_tokens"} or
                                  any(type(v) is not int or v < 0 for v in usage.values())):
            raise ValueError("invalid teacher usage")
        invoice = invoice_map.pop(key, None)
        if not api_live and invoice is not None:
            raise ValueError("non-API teacher cannot carry API invoice cash")
        tariff = (None if usage is None or not api_live else
                  (input_price * usage["prompt_tokens"] +
                   output_price * usage["completion_tokens"]) / 1_000_000)
        label = candidates.get(row["task_id"])
        valid_answer = bool(row["answer_sha256"]) and row.get("error_code") is None
        bound_candidate = bool(
            valid_answer and label and row["id"] in label["attempt_ids"] and
            label.get("source_id") == row["source_id"] and
            label.get("source_version") == row["source_version"] and
            source_hashes.get((row["source_id"], row["source_version"])) == row["raw_hash"] and
            label.get("raw_hash") == row["raw_hash"] and
            label.get("clean_hash") == row["clean_hash"] and
            label.get("model") == row["model"] and
            label.get("provider_mode") == row["transport_mode"] and
            (label.get("evidence_protocol") != "line_quote_v1" or
             line_attestations.get(row["task_id"], False)) and
            _answer_matches(row, label, raw_sources.get((row["source_id"],
                                                         row["source_version"]))))
        lines.append({"attempt_key": f"teacher:{row['id']}", "kind": row["request_kind"],
                      "reservation_id": row.get("reservation_id"),
                      "identity": {"task_id": row["task_id"], "source_id": row["source_id"],
                                   "source_version": row["source_version"],
                                   "raw_hash": row["raw_hash"], "clean_hash": row["clean_hash"]},
                      "status": "candidate" if bound_candidate else
                      "answer_unconverted" if valid_answer else "failed",
                      "mode": row["transport_mode"], "provider": provider,
                      "model": row["model"], "billable": api_live,
                      "usage": usage, "estimated_usd": str(_decimal(
                          row["estimated_cost_usd"], "teacher estimate")),
                      "request_latency_ms": (str(_decimal(row["latency_ms"], "teacher latency"))
                                             if row.get("latency_ms") is not None else None),
                      "tariff_usd": str(tariff) if tariff is not None else None,
                      "invoice_verified_usd": str(invoice) if invoice is not None else None,
                      "recorded_actual_usd": None,
                      "unknown_actual": api_live and invoice is None,
                      "candidate_bound": bound_candidate,
                      "unknown_local_resources": live and provider in {"local", "ollama"}})
    if invoice_map:
        raise ValueError("invoice references missing attempt")
    real = [item for item in lines if item["mode"] == "LIVE"]
    candidate_count = len({(item["identity"]["source_id"],
                             item["identity"]["source_version"])
                            for item in real if item.get("candidate_bound")})
    invoice_total = sum((Decimal(item["invoice_verified_usd"]) for item in real
                         if item["invoice_verified_usd"] is not None), Decimal(0))
    actual_total = sum((Decimal(item["invoice_verified_usd"] or
                                item["recorded_actual_usd"]) for item in real
                        if item["invoice_verified_usd"] is not None or
                        item["recorded_actual_usd"] is not None), Decimal(0))
    tariff_total = sum((Decimal(item["tariff_usd"]) for item in real
                        if item["tariff_usd"] is not None), Decimal(0))
    unknown = sum(item["unknown_actual"] for item in real)
    local_rows = [item for item in real if item.get("provider") in {"local", "ollama"}]
    local_latency = sum((Decimal(item["request_latency_ms"]) for item in local_rows
                         if item["request_latency_ms"] is not None), Decimal(0))
    local_missing_latency = sum(item["request_latency_ms"] is None for item in local_rows)
    reservation_report = None
    if budget is not None:
        saved = budget["reservations"]
        plan = budget.get("plan")
        if not isinstance(plan, dict):
            raise ValueError("T19 reservation state lacks a frozen plan")
        checked_plan = PersistentBudget(budget_state, max_calls=plan.get("max_calls"),
                                        max_usd=plan.get("max_usd"),
                                        max_training_seconds=plan.get("max_training_seconds"),
                                        price_usd=plan.get("price_usd"))
        ids = [line["reservation_id"] for line in real if line["reservation_id"] is not None]
        if len(ids) != len(set(ids)) or any(item not in saved for item in ids):
            raise ValueError("attempt reservation missing or duplicated in hot ledger")
        for line in real:
            reservation_id = line["reservation_id"]
            if reservation_id is not None and (
                    saved[reservation_id].get("calls") != 1 or
                    saved[reservation_id].get("kind") != line["kind"]):
                raise ValueError("HTTP attempt reservation call count or kind mismatch")
        reserved_calls = 0
        reserved_usd = Decimal(0)
        reserved_seconds = Decimal(0)
        for item in saved.values():
            if (not isinstance(item, dict) or type(item.get("calls")) is not int or
                    item["calls"] < 0 or item.get("kind") not in RESERVATION_KINDS):
                raise ValueError("invalid saved reservation")
            reserved_calls += item["calls"]
            row_usd = _decimal(item.get("usd"), "saved USD")
            if row_usd < item["calls"] * _decimal(checked_plan.price_usd, "price_usd"):
                raise ValueError("saved reservation understates call price")
            reserved_usd += row_usd
            reserved_seconds += _decimal(item.get("training_seconds"), "saved training seconds")
        if (reserved_calls > checked_plan.max_calls or
                reserved_usd > _decimal(checked_plan.max_usd, "max_usd") or
                reserved_seconds > _decimal(checked_plan.max_training_seconds,
                                            "max_training_seconds")):
            raise ValueError("T19 saved reservations exceed frozen plan")
        reservation_report = {"matched_attempts": len(ids),
                              "historical_unbound_attempts": len(real) - len(ids),
                              "reserved_without_attempt": sorted(set(saved) - set(ids)),
                              "reserved_calls": reserved_calls,
                              "reserved_usd": str(reserved_usd),
                              "reserved_training_seconds": str(reserved_seconds)}
    return {"version": LEDGER_VERSION, "implementation_sha256": _sha(Path(__file__).read_bytes()),
            "status": "NO_LIVE_ATTEMPTS" if not real else
            "PARTIAL_UNKNOWN" if (unknown or local_rows or reservation_report is not None and
                                  (reservation_report["historical_unbound_attempts"] or
                                   reservation_report["reserved_without_attempt"])) else
            "RECONCILED_ATTEMPTS",
            "input_sha256": {"sqlite_rows": _sha(_canonical(snapshot)),
                             "rate_card": _sha(card_bytes), "invoices": _sha(invoice_bytes)},
            "budget_state_sha256": _sha(budget_bytes) if budget_bytes is not None else None,
            "reservation_reconciliation": reservation_report,
            "rate_card": {"currency": "USD", "effective_date": card["effective_date"]},
            "allocation_policy": {
                "search_fetch": "each transport attempt belongs to its seed; batch API total is divided equally across distinct bound source candidates",
                "teacher": "each initial, HTTP retry and repair remains a separate task/source attempt",
                "cached_source": "no new API charge without an actual billable attempt",
                "multi_source": "batch allocation only; no source-specific all-in unit cost claimed"},
            "cost_categories": {
                "api": {"invoice_verified_cash_usd": str(invoice_total),
                        "tariff_estimate_usd": str(tariff_total),
                        "unverified_billable_attempts": unknown},
                "local_teacher": {"request_latency_ms_observed_sum": str(local_latency),
                                  "missing_latency_attempts": local_missing_latency,
                                  "measured_energy_kwh": None, "rental_usd": None,
                                  "depreciation_usd": None, "cash_usd": None},
                "training": {"measured_gpu_seconds": None, "configured_rental_estimate_usd": None,
                             "invoice_cash_usd": None, "energy_kwh": None,
                             "depreciation_usd": None},
                "deployment": {"measured_cpu_seconds": None, "cash_usd": None,
                               "depreciation_usd": None},
                "human": {"reviewer_minutes": None, "declared_rate_usd_per_hour": None,
                          "estimated_usd": None, "invoice_cash_usd": None}},
            "lines": lines, "summary": {"all_attempts": len(lines), "live_attempts": len(real),
                                  "source_versions": len(sources),
                                  "import_outcomes": sum(row["mode"] == "IMPORT" for row in outcomes),
                                  "simulated_or_import_attempts": len(lines) - len(real),
                                  "live_candidates": candidate_count,
                                  "unknown_actual_attempts": unknown,
                                  "unknown_local_resource_attempts": sum(
                                      item.get("unknown_local_resources", False) for item in real),
                                  "invoice_verified_usd": str(invoice_total),
                                  "recorded_actual_usd_including_invoice": str(actual_total),
                                  "tariff_estimate_usd": str(tariff_total),
                                  "api_invoice_per_candidate_usd":
                                  str(invoice_total / candidate_count)
                                  if candidate_count and not unknown else None,
                                  "api_tariff_per_candidate_estimate_usd":
                                  str(tariff_total / candidate_count) if candidate_count else None,
                                  "effective_reviewed_samples": None,
                                  "automatically_successful_requests": None,
                                  "all_in_unit_cost_usd": None},
            "scale_scenarios": {"10000": "BLOCKED_NO_REVIEWED_PILOT_YIELD",
                                "20000": "BLOCKED_NO_REVIEWED_PILOT_YIELD"}}


class PersistentBudget:
    """Reserve first, then dispatch; each unique attempt is charged once on resume."""

    def __init__(self, path: Path, *, max_calls: int, max_usd: object,
                 max_training_seconds: object, price_usd: object):
        self.path = path
        self.max_calls, self.max_usd = max_calls, max_usd
        self.max_training_seconds, self.price_usd = max_training_seconds, price_usd
        self._validated()

    def _validated(self) -> None:
        if type(self.max_calls) is not int or self.max_calls <= 0:
            raise ValueError("max_calls must be a positive integer")
        for name in ("max_usd", "max_training_seconds"):
            _decimal(getattr(self, name), name, positive=True)
        _decimal(self.price_usd, "price_usd", positive=True)

    def reserve(self, attempt_id: str, *, calls: int = 1, training_seconds: object = 0,
                usd: object | None = None, kind: str = "generic") -> dict:
        self._validated()
        if not isinstance(attempt_id, str) or not attempt_id.strip() or type(calls) is not int or calls < 0:
            raise ValueError("attempt ID and call count are invalid")
        if kind not in RESERVATION_KINDS:
            raise ValueError("reservation kind is invalid")
        cost = _decimal(self.price_usd if usd is None else usd, "reservation cost")
        seconds = _decimal(training_seconds, "training seconds")
        if cost < calls * _decimal(self.price_usd, "price_usd") or not (calls or cost or seconds):
            raise ValueError("reservation cannot understate call price or be empty")
        plan = {"max_calls": self.max_calls, "max_usd": str(_decimal(self.max_usd, "max_usd")),
                "max_training_seconds": str(_decimal(self.max_training_seconds,
                                                       "max_training_seconds")),
                "price_usd": str(_decimal(self.price_usd, "price_usd"))}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_suffix(self.path.suffix + ".lock")
        with lock.open("a+b") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            state = json.loads(self.path.read_text()) if self.path.exists() else {
                "version": LEDGER_VERSION, "plan": plan, "reservations": {}}
            if state.get("version") != LEDGER_VERSION or state.get("plan") != plan or not isinstance(
                    state.get("reservations"), dict):
                raise ValueError("budget plan or ledger version changed on resume")
            reservations = state["reservations"]
            for saved_id, saved in reservations.items():
                if (not isinstance(saved_id, str) or not saved_id or not isinstance(saved, dict) or
                        type(saved.get("calls")) is not int or saved["calls"] < 0 or
                        saved.get("kind") not in RESERVATION_KINDS or
                        _decimal(saved.get("usd"), "saved USD") <
                        saved["calls"] * _decimal(self.price_usd, "price_usd")):
                    raise ValueError("invalid saved reservation")
                _decimal(saved.get("training_seconds"), "saved training seconds")
            intended = {"calls": calls, "usd": str(cost),
                        "training_seconds": str(seconds), "kind": kind}
            used_calls = sum(item["calls"] for item in reservations.values())
            used_usd = sum((Decimal(item["usd"]) for item in reservations.values()), Decimal(0))
            used_seconds = sum((Decimal(item["training_seconds"]) for item in reservations.values()),
                               Decimal(0))
            if (used_calls > self.max_calls or used_usd > _decimal(self.max_usd, "max_usd") or
                    used_seconds > _decimal(self.max_training_seconds, "max_training_seconds")):
                raise ValueError("saved budget already exceeds plan")
            if attempt_id in reservations:
                if reservations[attempt_id] != intended:
                    raise ValueError("attempt reservation changed on resume")
                return state
            if (used_calls + calls > self.max_calls or used_usd + cost > _decimal(self.max_usd, "max_usd") or
                    used_seconds + seconds > _decimal(self.max_training_seconds,
                                                       "max_training_seconds")):
                raise ValueError("T19 hard budget exhausted before dispatch")
            reservations[attempt_id] = intended
            _write(self.path, state)
            return state


def project_scenarios(report: dict, pilot: dict, assumptions: dict) -> dict:
    """Estimate scale from individually reviewed live candidates, never a fixed yield."""
    if (not isinstance(pilot, dict) or not isinstance(assumptions, dict) or
            report.get("version") != LEDGER_VERSION or
            report.get("implementation_sha256") != _sha(Path(__file__).read_bytes())):
        raise ValueError("pilot, assumptions or report implementation invalid")
    live = {(line["identity"]["source_id"], line["identity"]["source_version"])
            for line in report["lines"] if line["mode"] == "LIVE" and
            line.get("candidate_bound") is True}
    records = pilot.get("records") if isinstance(pilot, dict) else None
    if (pilot.get("version") != "t19-reviewed-pilot-1" or not isinstance(records, list) or
            len(records) != len(live) or not live):
        raise ValueError("scenario needs a complete reviewed live candidate pilot")
    seen = set()
    effective = 0
    for row in records:
        if not isinstance(row, dict) or type(row.get("source_version")) is not int:
            raise ValueError("invalid pilot record")
        key = (row.get("source_id"), row["source_version"])
        if (key not in live or key in seen or type(row.get("effective")) is not bool or
                not isinstance(row.get("reviewer"), str) or not row["reviewer"].strip()):
            raise ValueError("pilot record lacks unique source and reviewer decision")
        try:
            date.fromisoformat(row["reviewed_at"][:10])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("pilot record needs review date") from error
        seen.add(key)
        effective += row["effective"]
    if not effective or seen != live:
        raise ValueError("pilot has no effective reviewed yield or incomplete coverage")
    yield_rate = Decimal(effective) / len(records)
    if assumptions.get("version") != "t19-scenario-assumptions-1":
        raise ValueError("versioned scenario assumptions required")
    result = {"version": "t19-scenario-1", "status": "ESTIMATE_FROM_EXTERNAL_REVIEW_DECLARATIONS",
              "implementation_sha256": _sha(Path(__file__).read_bytes()),
              "report_sha256": _sha(_canonical(report)),
              "pilot_sha256": _sha(_canonical(pilot)),
              "assumptions_sha256": _sha(_canonical(assumptions)),
              "pilot_candidates": len(records), "pilot_effective": effective,
              "pilot_yield": str(yield_rate), "reviewer_identity_verified": False,
              "uncertainty": "sensitivity assumptions only; no statistical confidence interval or real scale approval",
              "scenarios": {}}
    for label in ("low", "mid", "high"):
        row = assumptions.get("scenarios", {}).get(label)
        if not isinstance(row, dict):
            raise ValueError("three scenarios required")
        factor = _decimal(row.get("yield_factor"), "yield_factor", positive=True)
        scenario_yield = min(yield_rate * factor, Decimal(1))
        retry = _decimal(row.get("attempts_per_candidate"), "attempts_per_candidate",
                         positive=True)
        input_tokens = _decimal(row.get("input_tokens"), "input_tokens")
        output_tokens = _decimal(row.get("output_tokens"), "output_tokens")
        review_minutes = _decimal(row.get("review_minutes"), "review_minutes")
        throughput = _decimal(row.get("local_tokens_per_second"),
                              "local_tokens_per_second", positive=True)
        hardware_hour = _decimal(row.get("hardware_usd_per_hour"), "hardware_usd_per_hour")
        human_hour = _decimal(row.get("human_usd_per_hour"), "human_usd_per_hour")
        fx = _decimal(row.get("usd_to_local_currency"), "usd_to_local_currency", positive=True)
        search = _decimal(row.get("search_usd_per_call"), "search_usd_per_call")
        fetch = _decimal(row.get("fetch_usd_per_call"), "fetch_usd_per_call")
        teacher_in = _decimal(row.get("teacher_input_usd_per_million"),
                              "teacher_input_usd_per_million")
        teacher_out = _decimal(row.get("teacher_output_usd_per_million"),
                               "teacher_output_usd_per_million")
        per_candidate_api = retry * (search + fetch +
                                     (input_tokens * teacher_in + output_tokens * teacher_out) /
                                     1_000_000)
        targets = {}
        for target in (10_000, 20_000):
            count = int((Decimal(target) / scenario_yield).to_integral_value(rounding=ROUND_CEILING))
            api = per_candidate_api * count
            human = review_minutes * count * human_hour / 60
            local_hours = output_tokens * retry * count / throughput / 3600
            local = local_hours * hardware_hour
            targets[str(target)] = {"required_candidates": count,
                                    "api_estimate_usd": str(api),
                                    "human_estimate_usd": str(human),
                                    "local_teacher_hours_estimate": str(local_hours),
                                    "local_hardware_estimate_usd": str(local),
                                    "api_plus_human_usd": str(api + human),
                                    "api_plus_human_local_currency": str((api + human) * fx),
                                    "training_and_deployment_usd": None}
        result["scenarios"][label] = {"assumptions": row, "effective_yield": str(scenario_yield),
                                       "targets": targets}
    return result


def reconcile_training(final_manifest: Path, budget_state: Path,
                       invoice_usd: object | None = None) -> dict:
    """Read a finished real T15 pilot; configured hourly spend is an estimate."""
    final_bytes, state_bytes = final_manifest.read_bytes(), budget_state.read_bytes()
    final, state = json.loads(final_bytes), json.loads(state_bytes)
    preflight = final.get("preflight")
    if not isinstance(preflight, dict):
        raise ValueError("T15 final manifest lacks preflight")
    preflight_sha = _sha(json.dumps(preflight, sort_keys=True).encode())
    if (final.get("real_model_training") is not True or
            final.get("execution_scope") != "FULL_PILOT" or
            state.get("format") != "t15-budget-state-1" or
            final.get("preflight_sha256") != preflight_sha or
            state.get("preflight_sha256") != preflight_sha):
        raise ValueError("T15 Toy, tiny smoke or unbound training evidence is ineligible")
    elapsed = _decimal(final.get("elapsed_seconds"), "training elapsed")
    spent = _decimal(final.get("spent_usd"), "training estimated spend")
    state_elapsed = _decimal(state.get("elapsed_seconds"), "hot elapsed")
    state_spent = _decimal(state.get("spent_usd"), "hot estimated spend")
    hourly = _decimal(preflight.get("hourly_rate_usd"), "training hourly rate",
                      positive=True)
    if (elapsed < state_elapsed or spent < state_spent or
            abs(spent - elapsed * hourly / 3600) > Decimal("0.000001") or
            type(final.get("peak_gpu_memory_bytes")) is not int or
            final["peak_gpu_memory_bytes"] < 0):
        raise ValueError("T15 final, hot ledger and hourly estimate disagree")
    invoice = None if invoice_usd is None else _decimal(invoice_usd, "training invoice")
    return {"version": LEDGER_VERSION, "category": "training",
            "status": "INVOICE_DECLARED" if invoice is not None else "RESOURCE_MEASURED_CASH_UNKNOWN",
            "evidence_sha256": {"final_manifest": _sha(final_bytes),
                                 "hot_budget_state": _sha(state_bytes)},
            "preflight_sha256": preflight_sha, "elapsed_seconds": str(elapsed),
            "peak_gpu_memory_bytes": final["peak_gpu_memory_bytes"],
            "estimated_rental_usd": str(spent),
            "invoice_declared_usd": str(invoice) if invoice is not None else None,
            "energy_kwh": None, "depreciation_usd": None,
            "denominator_train_rows": final.get("train_rows"),
            "denominator_validated_effective_samples": None}
