"""T21 offline rollout assignments, redacted events, reports and atomic rollback."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

VERSION = "t21-rollout-5"
GUARD_VERSION = "t21-guard-1"
CORRECTION_FIELDS = {"name", "servings", "ingredients", "tasks", "holds",
                     "continuous_groups", "max_holding_seconds", "estimated_fields",
                     "confirmed", "source_type"}
OPAQUE_ID = re.compile(r"[A-Za-z0-9_-]{1,100}\Z")
UUID_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z")
PHASES = {"shadow", "canary"}
OUTCOMES = {"success", "review_required", "failure", "timeout", "fallback_success",
            "fallback_failed", "cancelled"}
ARMS = {"control", "local", "shadow_local"}
ROLLBACK_REASONS = {"manual", "threshold_breach", "critical_dependency",
                    "model_load_failure", "latency_breach", "missing_latency",
                    "budget_breach"}
ERROR_CODES = {None, "inference_failed", "validation_failed", "timeout", "source_not_found",
               "incomplete_source", "not_a_recipe", "multiple_recipes", "ambiguous_source",
               "unsupported_content", "queue_full", "model_unavailable",
               "critical_dependency", "cloud_fallback_failed", "rollback_cancelled"}
TIMINGS = ("enqueue_wait_ms", "local_queue_wait_ms", "model_ttft_ms", "generation_ms",
           "end_to_end_ms", "user_visible_ms")
EVENT_KEYS = {"event_id", "request_id", "arm", "outcome", "auto_pass", "fallback",
              "error_code", "mode", "source_class", "job_id", "source_id",
              "source_version", "source_hash", "recipe_id", "recipe_sha256",
              "recipe_field_digests",
              "input_tokens", "output_tokens",
              "api_cash_usd", "local_estimate_usd", "critical_dependency_error", *TIMINGS}


def _hex_digest(value: str) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(char in "0123456789abcdef"
                                                                for char in value)


def _stored_request_id(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 1000:
        raise ValueError("request identity invalid")
    if UUID_ID.fullmatch(value) or _hex_digest(value):
        return value
    return hashlib.sha256(("t21-request-id:\n" + value).encode()).hexdigest()


def recipe_digest(recipe: dict) -> str:
    if not isinstance(recipe, dict):
        raise ValueError("recipe snapshot must be a JSON object")
    return hashlib.sha256(json.dumps(recipe, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def recipe_field_digests(recipe: dict) -> dict[str, str]:
    if not isinstance(recipe, dict) or not CORRECTION_FIELDS <= set(recipe):
        raise ValueError("Recipe fields needed for correction comparison are missing")
    return {field: recipe_digest({field: recipe[field]}) for field in sorted(CORRECTION_FIELDS)}


def _money(value: object) -> Decimal | None:
    if value is None:
        return None
    if type(value) not in (str, int, float):
        raise ValueError("money must be a finite nonnegative decimal")
    try:
        amount = Decimal(str(value))
    except Exception as error:
        raise ValueError("money must be a finite nonnegative decimal") from error
    if not amount.is_finite() or amount < 0:
        raise ValueError("money must be a finite nonnegative decimal")
    return amount


def _timing(value: object) -> float | None:
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("timing must be a finite nonnegative number")
    return float(value)


def _percentile(values: list[float], percentage: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * percentage) - 1)]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RolloutStore:
    def __init__(self, database: Path):
        self.database = database
        database.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(database, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS rollout_state (
                id INTEGER PRIMARY KEY CHECK(id=1), version TEXT NOT NULL, scope TEXT NOT NULL,
                phase TEXT NOT NULL, release_sha TEXT NOT NULL, prior_release_sha TEXT,
                canary_percent INTEGER NOT NULL, generation INTEGER NOT NULL,
                stop_reason TEXT, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS assignments (
                request_id TEXT PRIMARY KEY, principal_hash TEXT NOT NULL,
                source_hash TEXT NOT NULL, release_sha TEXT NOT NULL,
                phase TEXT NOT NULL, mode TEXT NOT NULL, source_class TEXT NOT NULL,
                visible_arm TEXT NOT NULL, generation INTEGER NOT NULL,
                assigned_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS rollout_events (
                event_id TEXT PRIMARY KEY, request_id TEXT NOT NULL, arm TEXT NOT NULL,
                payload_json TEXT NOT NULL, recorded_at TEXT NOT NULL,
                UNIQUE(request_id,arm),
                FOREIGN KEY(request_id) REFERENCES assignments(request_id));
            CREATE TABLE IF NOT EXISTS rollback_receipts (
                receipt_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS correction_candidates (
                candidate_id TEXT PRIMARY KEY, request_id TEXT NOT NULL,
                recipe_id TEXT NOT NULL, original_sha256 TEXT NOT NULL,
                corrected_sha256 TEXT NOT NULL, changed_fields_json TEXT NOT NULL,
                field_digests_json TEXT,
                source_hash TEXT NOT NULL, release_sha TEXT NOT NULL,
                review_status TEXT NOT NULL CHECK(review_status='pending_human_review'),
                training_eligible INTEGER NOT NULL CHECK(training_eligible=0),
                created_at TEXT NOT NULL,
                FOREIGN KEY(request_id) REFERENCES assignments(request_id));
            CREATE TABLE IF NOT EXISTS rollout_guard (
                id INTEGER PRIMARY KEY CHECK(id=1), policy_json TEXT NOT NULL,
                policy_sha256 TEXT NOT NULL, configured_at TEXT NOT NULL);
        """)
        self.db.execute("PRAGMA foreign_keys=ON")

    def close(self) -> None:
        self.db.close()

    def _state(self) -> dict:
        row = self.db.execute("SELECT * FROM rollout_state WHERE id=1").fetchone()
        if row is None:
            raise ValueError("T21 rollout state is not initialized")
        if row["version"] != VERSION:
            raise ValueError("T21 rollout state version differs; start a new simulation database")
        return dict(row)

    def _guard_policy(self) -> dict | None:
        row = self.db.execute("SELECT policy_json,policy_sha256 FROM rollout_guard WHERE id=1").fetchone()
        if row is None:
            return None
        if hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
            raise ValueError("T21 frozen guard changed on disk")
        return json.loads(row[0])

    def configure_guard(self, policy: dict) -> dict:
        """Freeze a simulation-only guard before the first observed assignment."""
        required = {"version", "scope", "target_profile_sha256", "min_terminal",
                    "min_auto_pass_rate", "max_fallback_rate", "max_timeout_rate",
                    "max_p95_end_to_end_ms"}
        if not isinstance(policy, dict) or set(policy) != required or policy.get(
                "version") != GUARD_VERSION or policy.get("scope") != "SIMULATED_FIXTURE" or not (
                _hex_digest(policy.get("target_profile_sha256"))) or type(policy.get(
                "min_terminal")) is not int or not 1 <= policy["min_terminal"] <= 10000:
            raise ValueError("T21 guard needs an explicit self-authored simulation profile")
        for name in ("min_auto_pass_rate", "max_fallback_rate", "max_timeout_rate"):
            value = policy[name]
            if type(value) not in (float, int) or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("T21 guard rate target invalid")
        latency = policy["max_p95_end_to_end_ms"]
        if type(latency) not in (float, int) or not math.isfinite(latency) or latency <= 0:
            raise ValueError("T21 guard latency target invalid")
        content = json.dumps(policy, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(content.encode()).hexdigest()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            state = self._state()
            if state["phase"] != "shadow" or self.db.execute(
                    "SELECT COUNT(*) FROM assignments").fetchone()[0]:
                raise ValueError("T21 guard must freeze before any shadow assignment")
            existing = self.db.execute("SELECT policy_sha256 FROM rollout_guard WHERE id=1").fetchone()
            if existing and existing[0] != digest:
                raise ValueError("T21 guard policy is immutable")
            if not existing:
                self.db.execute("INSERT INTO rollout_guard VALUES (1,?,?,?)", (content, digest, _now()))
            self.db.commit()
            return {"version": GUARD_VERSION, "policy_sha256": digest,
                    "status": "SIMULATED_GUARD_ONLY"}
        except BaseException:
            self.db.rollback()
            raise

    def initialize(self, *, release_sha: str, prior_release_sha: str | None,
                   phase: str, canary_percent: int = 0, scope: str = "SIMULATED") -> dict:
        if scope != "SIMULATED":
            raise ValueError("T21 LIVE rollout blocked until real shadow, targets and approval")
        if (phase != "shadow" or not _hex_digest(release_sha) or
                prior_release_sha is not None and not _hex_digest(prior_release_sha) or
                type(canary_percent) is not int or
                canary_percent != 0):
            raise ValueError("invalid fixed rollout configuration")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.db.execute("SELECT 1 FROM rollout_state WHERE id=1").fetchone():
                raise ValueError("rollout already initialized; restart must reuse state")
            self.db.execute("INSERT INTO rollout_state VALUES (1,?,?,?,?,?,?,1,NULL,?)",
                            (VERSION, scope, phase, release_sha, prior_release_sha,
                             canary_percent, _now()))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        return self._state()

    def assign(self, *, request_id: str, principal_hash: str, source_hash: str,
               mode: str, source_class: str) -> dict:
        request_id = _stored_request_id(request_id)
        if (not _hex_digest(principal_hash) or not _hex_digest(source_hash) or
                mode not in {"extract_text", "retrieve_by_name"} or
                source_class not in {"full_text", "name_only", "image", "unknown"}):
            raise ValueError("assignment identity or classification invalid")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            state = self._state()
            if state["phase"] == "rolled_back":
                raise ValueError("rollout stopped; no local assignment may be reused")
            existing = self.db.execute("SELECT * FROM assignments WHERE request_id=?",
                                       (request_id,)).fetchone()
            if existing:
                result = dict(existing)
                if (result["principal_hash"] != principal_hash or
                        result["source_hash"] != source_hash or result["mode"] != mode or
                        result["source_class"] != source_class):
                    raise ValueError("request ID reused with different input identity")
                if result["generation"] != state["generation"]:
                    raise ValueError("prior-phase assignment cannot be dispatched after transition")
                self.db.commit()
                return result
            bucket = int(hashlib.sha256((state["release_sha"] + principal_hash).encode()).hexdigest(), 16) % 100
            visible = ("control" if state["phase"] == "shadow" or
                       bucket >= state["canary_percent"] else "local")
            self.db.execute("INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (request_id, principal_hash, source_hash, state["release_sha"],
                             state["phase"], mode, source_class, visible,
                             state["generation"], _now()))
            result = dict(self.db.execute("SELECT * FROM assignments WHERE request_id=?",
                                          (request_id,)).fetchone())
            self.db.commit()
            return result
        except BaseException:
            self.db.rollback()
            raise

    def record(self, event: dict) -> dict:
        if not isinstance(event, dict) or set(event) - EVENT_KEYS or not {
                "event_id", "request_id", "arm", "outcome", "auto_pass", "fallback"} <= set(event):
            raise ValueError("T21 event contains raw/private or missing fields")
        request_id = _stored_request_id(event["request_id"])
        if not isinstance(event["event_id"], str) or len(event["event_id"]) > 1100:
            raise ValueError("invalid terminal event fields")
        event = {**event, "request_id": request_id,
                 "event_id": request_id + "_" + str(event["arm"])}
        if event.get("recipe_id") is not None:
            event["recipe_id"] = _stored_request_id(event["recipe_id"])
        if (not isinstance(event["event_id"], str) or not OPAQUE_ID.fullmatch(event["event_id"]) or
                event["arm"] not in ARMS or event["outcome"] not in OUTCOMES or
                type(event["auto_pass"]) is not bool or type(event["fallback"]) is not bool or
                event.get("error_code") not in ERROR_CODES or
                type(event.get("critical_dependency_error", False)) is not bool):
            raise ValueError("invalid terminal event fields")
        if (event["auto_pass"] and (event["outcome"] != "success" or event["fallback"] or
                                     event.get("critical_dependency_error", False)) or
                event["outcome"] == "success" and event.get("error_code") is not None or
                event["outcome"] in {"failure", "timeout", "fallback_failed", "cancelled"} and
                event.get("error_code") is None):
            raise ValueError("event outcome, fallback and error code contradict")
        for name in TIMINGS:
            _timing(event.get(name))
        for name in ("input_tokens", "output_tokens", "source_version"):
            value = event.get(name)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError("invalid event count")
        for name in ("api_cash_usd", "local_estimate_usd"):
            _money(event.get(name))
        for name in ("source_hash", "recipe_sha256"):
            if event.get(name) is not None and not _hex_digest(event[name]):
                raise ValueError("invalid event source digest")
        field_digests = event.get("recipe_field_digests")
        if field_digests is not None and (not isinstance(field_digests, dict) or
                                          set(field_digests) != CORRECTION_FIELDS or
                                          any(not _hex_digest(value)
                                              for value in field_digests.values())):
            raise ValueError("invalid recipe field digest snapshot")
        for name in ("mode", "source_class", "job_id", "source_id"):
            value = event.get(name)
            if value is not None and (not isinstance(value, str) or
                                      (name in {"job_id", "source_id"} and
                                       not (UUID_ID.fullmatch(value) or _hex_digest(value))) or
                                      (name == "mode" and value not in
                                       {"extract_text", "retrieve_by_name"}) or
                                      (name == "source_class" and value not in
                                       {"full_text", "name_only", "image", "unknown"})):
                raise ValueError("invalid redacted event label")
        if event.get("job_id") is not None and event["job_id"] != event["request_id"]:
            raise ValueError("event job ID differs from assigned request ID")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            assignment = self.db.execute("SELECT * FROM assignments WHERE request_id=?",
                                         (event["request_id"],)).fetchone()
            if assignment is None:
                raise ValueError("event has no assigned request")
            assignment = dict(assignment)
            state = self._state()
            permitted = ({"control", "shadow_local"} if assignment["phase"] == "shadow" else
                         {assignment["visible_arm"]})
            if (event["arm"] not in permitted or
                    event.get("source_hash", assignment["source_hash"]) != assignment["source_hash"] or
                    event.get("mode", assignment["mode"]) != assignment["mode"] or
                    event.get("source_class", assignment["source_class"]) != assignment["source_class"]):
                raise ValueError("event differs from assignment or rollout has stopped")
            normalized = {**event, "source_hash": assignment["source_hash"],
                          "mode": assignment["mode"], "source_class": assignment["source_class"]}
            content = json.dumps(normalized, sort_keys=True, separators=(",", ":"), allow_nan=False)
            existing = self.db.execute("SELECT payload_json FROM rollout_events WHERE event_id=?",
                                       (event["event_id"],)).fetchone()
            if existing is not None:
                if existing[0] != content:
                    raise ValueError("event ID reused with different result")
                self.db.commit()
                return normalized
            else:
                if (state["generation"] != assignment["generation"] or
                        state["phase"] == "rolled_back"):
                    raise ValueError("event differs from assignment or rollout has stopped")
                self.db.execute("INSERT INTO rollout_events VALUES (?,?,?,?,?)",
                                (event["event_id"], event["request_id"], event["arm"], content,
                                 _now()))
            breach = self._threshold_breach_locked()
            if breach is not None:
                receipt_id = hashlib.sha256(("t21-guard:\n" + event["event_id"]).encode()).hexdigest()
                self._rollback_locked(receipt_id, breach)
            self.db.commit()
            return normalized
        except BaseException:
            self.db.rollback()
            raise

    def _threshold_breach_locked(self) -> str | None:
        if self._state()["phase"] != "canary":
            return None
        policy = self._guard_policy()
        if policy is None:
            raise ValueError("T21 canary has no frozen guard")
        assignments = [dict(row) for row in self.db.execute(
            "SELECT request_id,visible_arm FROM assignments WHERE phase='canary'")]
        if not assignments:
            return None
        events = {row["request_id"]: json.loads(row["payload_json"])
                  for row in self.db.execute("SELECT request_id,payload_json FROM rollout_events "
                                             "WHERE arm IN ('control','local')")}
        visible = [events.get(row["request_id"]) for row in assignments]
        terminal = [item for item in visible if item is not None]
        local_assigned = [row for row in assignments if row["visible_arm"] == "local"]
        local = [events.get(row["request_id"]) for row in local_assigned]
        local_terminal = [item for item in local if item is not None]
        if any(item is not None and item.get("critical_dependency_error") for item in local):
            return "critical_dependency"
        if any(item is not None and item.get("error_code") == "model_unavailable"
               for item in local):
            return "model_load_failure"
        if any(item.get("end_to_end_ms") is None for item in local_terminal):
            return "missing_latency"
        latencies = [item["end_to_end_ms"] for item in local_terminal
                     if item.get("end_to_end_ms") is not None]
        if (latencies and _percentile(latencies, .95) > policy["max_p95_end_to_end_ms"]):
            return "latency_breach"
        if len(terminal) < policy["min_terminal"]:
            return None
        eligible = len(local_assigned)
        if eligible == 0:
            return None
        if (sum(item["auto_pass"] for item in local_terminal) / eligible <
                policy["min_auto_pass_rate"] or
                sum(item["fallback"] for item in local_terminal) / eligible >
                policy["max_fallback_rate"] or
                sum(item["outcome"] == "timeout" for item in local_terminal) / eligible >
                policy["max_timeout_rate"]):
            return "threshold_breach"
        return None

    def promote(self, *, canary_percent: int) -> dict:
        """Simulation-only transition after every shadow control/local pair is terminal."""
        if type(canary_percent) is not int or not 1 <= canary_percent <= 10:
            raise ValueError("canary percent must be 1..10")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            state = self._state()
            if state["scope"] != "SIMULATED" or state["phase"] != "shadow":
                raise ValueError("shadow phase required before canary")
            if self._guard_policy() is None:
                raise ValueError("frozen T21 simulation guard required before canary")
            total = self.db.execute("SELECT COUNT(*) FROM assignments WHERE phase='shadow'").fetchone()[0]
            pairs = self.db.execute("""SELECT COUNT(*) FROM assignments a WHERE a.phase='shadow'
                AND EXISTS (SELECT 1 FROM rollout_events e WHERE e.request_id=a.request_id
                            AND e.arm='control')
                AND EXISTS (SELECT 1 FROM rollout_events e WHERE e.request_id=a.request_id
                            AND e.arm='shadow_local')""").fetchone()[0]
            critical = self.db.execute("SELECT payload_json FROM rollout_events WHERE arm='shadow_local'")
            if (total == 0 or pairs != total or any(json.loads(row[0]).get(
                    "critical_dependency_error", False) for row in critical)):
                raise ValueError("paired shadow evidence incomplete or critical error observed")
            self.db.execute("UPDATE rollout_state SET phase='canary',canary_percent=?,"
                            "generation=generation+1,updated_at=? WHERE id=1",
                            (canary_percent, _now()))
            self.db.commit()
            return self._state()
        except BaseException:
            self.db.rollback()
            raise

    def _rollback_locked(self, receipt_id: str, reason: str) -> dict:
        prior = self.db.execute("SELECT payload_json FROM rollback_receipts WHERE receipt_id=?",
                                (receipt_id,)).fetchone()
        if prior:
            receipt = json.loads(prior[0])
            if receipt["reason"] != reason:
                raise ValueError("rollback receipt ID reused with another reason")
            return receipt
        state = self._state()
        if state["phase"] == "rolled_back":
            raise ValueError("rollout already stopped under another receipt")
        pending = self.db.execute("""SELECT a.request_id,a.phase,a.visible_arm FROM assignments a
                WHERE NOT EXISTS (SELECT 1 FROM rollout_events e WHERE e.request_id=a.request_id
                  AND e.arm=a.visible_arm)""").fetchall()
        for row in pending:
            event = {"event_id": "rollback:" + row["request_id"],
                     "request_id": row["request_id"], "arm": row["visible_arm"],
                     "outcome": "cancelled", "auto_pass": False, "fallback": False,
                     "error_code": "rollback_cancelled"}
            self.db.execute("INSERT INTO rollout_events VALUES (?,?,?,?,?)",
                            (event["event_id"], event["request_id"], event["arm"],
                             json.dumps(event, sort_keys=True, separators=(",", ":")), _now()))
        shadow_pending = self.db.execute("""SELECT a.request_id FROM assignments a
                WHERE a.phase='shadow' AND NOT EXISTS
                  (SELECT 1 FROM rollout_events e WHERE e.request_id=a.request_id
                   AND e.arm='shadow_local')""").fetchall()
        for row in shadow_pending:
            event = {"event_id": "rollback_shadow:" + row["request_id"],
                     "request_id": row["request_id"], "arm": "shadow_local",
                     "outcome": "cancelled", "auto_pass": False, "fallback": False,
                     "error_code": "rollback_cancelled"}
            self.db.execute("INSERT INTO rollout_events VALUES (?,?,?,?,?)",
                            (event["event_id"], event["request_id"], event["arm"],
                             json.dumps(event, sort_keys=True, separators=(",", ":")), _now()))
        next_route = state["prior_release_sha"] or "manual"
        self.db.execute("UPDATE rollout_state SET phase='rolled_back',generation=generation+1,"
                        "stop_reason=?,updated_at=? WHERE id=1", (reason, _now()))
        receipt = {"version": VERSION, "receipt_id": receipt_id, "reason": reason,
                   "release_sha": state["release_sha"], "next_route": next_route,
                   "cancelled_visible_requests": len(pending),
                   "cancelled_shadow_requests": len(shadow_pending), "at": _now()}
        self.db.execute("INSERT INTO rollback_receipts VALUES (?,?)", (receipt_id,
                        json.dumps(receipt, sort_keys=True, separators=(",", ":"))))
        return receipt

    def rollback(self, *, receipt_id: str, reason: str) -> dict:
        receipt_id = _stored_request_id(receipt_id)
        if reason not in ROLLBACK_REASONS:
            raise ValueError("rollback receipt and reason required")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            receipt = self._rollback_locked(receipt_id, reason)
            self.db.commit()
            return receipt
        except BaseException:
            self.db.rollback()
            raise

    def submit_correction(self, *, request_id: str, recipe_id: str,
                          original_sha256: str, corrected_sha256: str,
                          changed_fields: list[str],
                          field_digests: dict[str, str] | None = None) -> dict:
        """Queue only a reference to an edited saved Recipe, never training data."""
        request_id = _stored_request_id(request_id)
        recipe_id = _stored_request_id(recipe_id)
        if (not _hex_digest(original_sha256) or not _hex_digest(corrected_sha256) or
                original_sha256 == corrected_sha256 or
                not isinstance(changed_fields, list) or not changed_fields or
                len(changed_fields) > len(CORRECTION_FIELDS) or any(type(field) is not str or
                                                           field not in CORRECTION_FIELDS
                                                           for field in changed_fields) or
                len(set(changed_fields)) != len(changed_fields)):
            raise ValueError("correction identity, revision or changed fields invalid")
        if field_digests is not None and (not isinstance(field_digests, dict) or
                                          set(field_digests) != CORRECTION_FIELDS or
                                          any(not _hex_digest(value)
                                              for value in field_digests.values())):
            raise ValueError("correction field digest snapshot invalid")
        fields = sorted(changed_fields)
        field_json = (json.dumps(field_digests, sort_keys=True, separators=(",", ":"))
                      if field_digests is not None else None)
        candidate_id = hashlib.sha256(("t21-correction:\n" + request_id + ":" +
                                       corrected_sha256).encode()).hexdigest()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self._state()
            assignment = self.db.execute("SELECT * FROM assignments WHERE request_id=?",
                                         (request_id,)).fetchone()
            if assignment is None:
                raise ValueError("correction has no assigned original request")
            visible = self.db.execute("SELECT payload_json FROM rollout_events WHERE request_id=? "
                                      "AND arm=?", (request_id, assignment["visible_arm"])).fetchone()
            if visible is None:
                raise ValueError("correction original draft is not terminal")
            event = json.loads(visible[0])
            if (event["outcome"] not in {"success", "fallback_success"} or
                    not _hex_digest(event.get("recipe_sha256")) or
                    event.get("recipe_id") != recipe_id):
                raise ValueError("correction original draft hash is unavailable")
            existing = self.db.execute("SELECT * FROM correction_candidates WHERE candidate_id=?",
                                       (candidate_id,)).fetchone()
            if existing is not None:
                if (existing["recipe_id"] != recipe_id or
                        existing["original_sha256"] != original_sha256 or
                        json.loads(existing["changed_fields_json"]) != fields or
                        existing["field_digests_json"] != field_json):
                    raise ValueError("correction ID reused with different revision")
                self.db.commit()
                return dict(existing)
            latest = self.db.execute("SELECT corrected_sha256,field_digests_json "
                                     "FROM correction_candidates "
                                     "WHERE request_id=? ORDER BY rowid DESC LIMIT 1",
                                     (request_id,)).fetchone()
            if latest is not None:
                if (original_sha256 != latest["corrected_sha256"] or
                        latest["field_digests_json"] is None or field_digests is None):
                    raise ValueError("later correction needs the prior field digest snapshot")
                previous_fields = json.loads(latest["field_digests_json"])
            else:
                previous_fields = event.get("recipe_field_digests")
            if latest is None and original_sha256 != event["recipe_sha256"]:
                raise ValueError("correction revision does not follow saved draft")
            if previous_fields is not None and field_digests is not None and {
                    field for field in CORRECTION_FIELDS if previous_fields[field] !=
                    field_digests[field]} != set(fields):
                raise ValueError("correction changed fields differ from saved revision digests")
            self.db.execute("INSERT INTO correction_candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (candidate_id, request_id, recipe_id, original_sha256,
                             corrected_sha256, json.dumps(fields, separators=(",", ":")),
                             field_json,
                             assignment["source_hash"], assignment["release_sha"],
                             "pending_human_review", 0, _now()))
            candidate = dict(self.db.execute("SELECT * FROM correction_candidates WHERE "
                                             "candidate_id=?", (candidate_id,)).fetchone())
            self.db.commit()
            return candidate
        except BaseException:
            self.db.rollback()
            raise

    def report(self) -> dict:
        self.db.execute("BEGIN")
        try:
            state = self._state()
            policy = self._guard_policy()
            assignments = [dict(row) for row in self.db.execute(
                "SELECT * FROM assignments ORDER BY request_id")]
            events = [dict(row) for row in self.db.execute(
                "SELECT * FROM rollout_events ORDER BY request_id,arm")]
            corrections = [dict(row) for row in self.db.execute(
                "SELECT * FROM correction_candidates ORDER BY candidate_id")]
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        by_key = {(item["request_id"], item["arm"]): json.loads(item["payload_json"])
                  for item in events}
        visible = [by_key.get((item["request_id"], item["visible_arm"])) for item in assignments]
        completed = [item for item in visible if item is not None]
        local_canary = [event for assignment, event in zip(assignments, visible)
                        if assignment["phase"] == "canary" and
                        assignment["visible_arm"] == "local"]
        local_done = [item for item in local_canary if item is not None]
        shadow = [by_key.get((item["request_id"], "shadow_local")) for item in assignments
                  if item["phase"] == "shadow"]
        shadow_done = [item for item in shadow if item is not None]
        timings = {name: {"n": sum(item.get(name) is not None for item in completed),
                          "p50_ms": _percentile([item[name] for item in completed
                                                 if item.get(name) is not None], .50),
                          "p95_ms": _percentile([item[name] for item in completed
                                                 if item.get(name) is not None], .95)}
                   for name in TIMINGS}
        cost = {arm: {"api_cash_usd": str(sum((_money(item.get("api_cash_usd")) or Decimal(0)
                                               for item in group), Decimal(0))),
                      "api_cash_unknown": sum(item.get("api_cash_usd") is None for item in group),
                      "local_estimate_usd": str(sum((_money(item.get("local_estimate_usd"))
                                                     or Decimal(0) for item in group), Decimal(0))),
                      "local_cost_unknown": sum(item.get("local_estimate_usd") is None
                                                for item in group)}
                for arm, group in (("visible", completed), ("shadow", shadow_done))}
        data = {"version": VERSION, "scope": state["scope"], "phase": state["phase"],
                "release_sha": state["release_sha"], "generation": state["generation"],
                "guard_scope": policy["scope"] if policy else None,
                "guard_policy_sha256": hashlib.sha256(json.dumps(
                    policy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                if policy else None,
                "state": state, "eligible": len(assignments),
                "assigned_local": sum(item["visible_arm"] == "local" for item in assignments),
                "assigned_control": sum(item["visible_arm"] == "control" for item in assignments),
                "visible_terminal": len(completed), "visible_missing": len(assignments)-len(completed),
                "automatic_pass": sum(item["auto_pass"] for item in completed),
                "fallback": sum(item["fallback"] for item in completed),
                "critical_dependency_errors": sum(item.get("critical_dependency_error", False)
                                                  for item in completed),
                "outcome_counts": {name: sum(item["outcome"] == name for item in completed)
                                   for name in sorted(OUTCOMES)},
                "shadow_assigned": len(shadow), "shadow_terminal": len(shadow_done),
                "shadow_missing": len(shadow)-len(shadow_done),
                "candidate_gate": {
                    "assigned_local": len(local_canary), "terminal_local": len(local_done),
                    "automatic_pass_local": sum(item["auto_pass"] for item in local_done),
                    "fallback_local": sum(item["fallback"] for item in local_done),
                    "timeout_local": sum(item["outcome"] == "timeout" for item in local_done),
                    "latency_observed_local": sum(item.get("end_to_end_ms") is not None
                                                  for item in local_done),
                    "latency_missing_local": sum(item.get("end_to_end_ms") is None
                                                 for item in local_done),
                    "latency_p95_ms": _percentile([item["end_to_end_ms"] for item in local_done
                                                   if item.get("end_to_end_ms") is not None], .95),
                    "automatic_pass_rate_local": (sum(item["auto_pass"] for item in local_done) /
                                                  len(local_canary) if local_canary else None),
                    "fallback_rate_local": (sum(item["fallback"] for item in local_done) /
                                            len(local_canary) if local_canary else None)},
                "correction_candidates": len(corrections),
                "correction_rate": None,
                "user_decision_denominator": None,
                "timings": timings, "cost": cost,
                "slices": self._slices(assignments, visible),
                "raw_event_count": len(events),
                "raw_sha256": hashlib.sha256(json.dumps(
                    {"assignments": assignments, "events": events,
                     "corrections": corrections}, sort_keys=True,
                    separators=(",", ":")).encode()).hexdigest(),
                "status": "SIMULATED_NOT_RELEASE_ACCEPTANCE"}
        data["automatic_pass_rate"] = (data["automatic_pass"] / data["eligible"]
                                       if data["eligible"] else None)
        data["fallback_rate"] = data["fallback"] / data["eligible"] if data["eligible"] else None
        return data

    @staticmethod
    def _slices(assignments: list[dict], visible: list[dict | None]) -> dict:
        result = {}
        for assignment, event in zip(assignments, visible):
            key = assignment["mode"] + "/" + assignment["source_class"] + "/" + assignment["visible_arm"]
            row = result.setdefault(key, {"eligible": 0, "terminal": 0, "automatic_pass": 0,
                                          "fallback": 0})
            row["eligible"] += 1
            if event is not None:
                row["terminal"] += 1
                row["automatic_pass"] += event["auto_pass"]
                row["fallback"] += event["fallback"]
        return result
