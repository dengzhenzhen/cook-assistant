"""T10 external human-review audit and immutable gold-set freeze."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)
from service.completion_json import strict_completion_json

from .contract import TaskRequest, TaskResult
from .output_contract import DirectOutput, LayeredOutput, convert_direct, convert_layered
from .semantic_validation import validate_candidate

REVIEW_VERSION = "t10-1.0"
STRATA = {"normal", "noisy", "insufficient", "continuous", "unseen_name"}
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Span(StrictModel):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)


class FieldNote(StrictModel):
    field_path: str = Field(min_length=1)
    code: str = Field(min_length=1)
    explanation: str = Field(min_length=5)
    evidence: list[Span] = Field(default_factory=list)


class MetricLabel(StrictModel):
    field_path: str = Field(min_length=1)
    state: str = Field(pattern="^(explicit|estimated|unknown|missing)$")
    normalized_value: str | None = None
    evidence: list[Span] = Field(default_factory=list)
    explanation: str = Field(min_length=5)

    @model_validator(mode="after")
    def state_evidence(self):
        if self.state in {"explicit", "unknown"} and not self.evidence:
            raise ValueError("source-backed metric needs evidence")
        if self.state in {"explicit", "estimated", "unknown"} and not self.normalized_value:
            raise ValueError("metric needs a normalized value")
        return self


class MetricAnnotations(StrictModel):
    ingredient_entities: list[MetricLabel]
    quantity_units: list[MetricLabel]
    durations: list[MetricLabel]
    insufficient_source: bool
    unsupported_additions: list[FieldNote]
    critical_edges: list[MetricLabel]
    continuous_groups: list[MetricLabel]


PersonId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Review(StrictModel):
    reviewer_id: PersonId
    reviewed_at: datetime
    independent: bool
    decision: str = Field(pattern="^(approved|rejected|needs_edit)$")
    field_errors: list[FieldNote]
    critical_edges: list[str]
    continuous_groups: list[str]

    @field_validator("reviewed_at")
    @classmethod
    def aware_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("review time requires timezone")
        return value


class Resolution(StrictModel):
    code: str = Field(min_length=1)
    field_path: str = Field(min_length=1)
    decision: str = Field(min_length=1)
    explanation: str = Field(min_length=5)
    arbitrator_id: PersonId
    arbitrated_at: datetime

    @field_validator("arbitrated_at")
    @classmethod
    def aware_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("arbitration time requires timezone")
        return value


class FinalReview(StrictModel):
    decision: str = Field(pattern="^(approved|rejected|needs_edit)$")
    adjudicator_id: PersonId
    adjudicated_at: datetime
    kind: str = Field(pattern="^(recipe|non_success)$")
    route: str | None = None
    output: dict | None = None
    expected_status: str
    expected_error_code: str | None = None
    insufficient_reason: str | None = None
    insufficient_evidence: list[Span] = Field(default_factory=list)
    resolutions: list[Resolution]
    metrics: MetricAnnotations

    @field_validator("adjudicated_at")
    @classmethod
    def aware_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("adjudication time requires timezone")
        return value

    @model_validator(mode="after")
    def kind_fields(self):
        if self.kind == "recipe" and (self.route not in {"direct", "layered"} or self.output is None or
                                       self.expected_status != "success" or
                                       self.expected_error_code is not None or
                                       self.metrics.insufficient_source):
            raise ValueError("recipe final needs route/output and sufficient-source label")
        if self.kind == "non_success":
            if self.output is not None or self.route is not None or not self.insufficient_reason:
                raise ValueError("non-success final cannot invent recipe output")
            TaskResult.model_validate({"status": self.expected_status,
                                       "error_code": self.expected_error_code,
                                       "message": self.insufficient_reason})
            if self.expected_status == "success" or self.metrics.insufficient_source != (
                self.expected_status == "insufficient_information"
            ):
                raise ValueError("non-success metric must match T01 status")
        return self


class SourceRef(StrictModel):
    source_id: str = Field(min_length=1)
    source_version: int = Field(ge=1)
    raw_hash: str
    clean_hash: str | None
    family_id: str = Field(min_length=1)
    mode: str = Field(min_length=1)

    @field_validator("raw_hash")
    @classmethod
    def hash_format(cls, value: str) -> str:
        if not SHA256.fullmatch(value):
            raise ValueError("invalid SHA256")
        return value

    @field_validator("clean_hash")
    @classmethod
    def optional_hash_format(cls, value: str | None) -> str | None:
        if value is not None and not SHA256.fullmatch(value):
            raise ValueError("invalid clean SHA256")
        return value


class RequestProvenance(StrictModel):
    kind: str = Field(pattern="^(external_user_input|licensed_source|self_authored_fixture)$")
    intake_id: str = Field(min_length=1)
    recorded_at: datetime
    declaration: str = Field(min_length=5)

    @field_validator("recorded_at")
    @classmethod
    def aware_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("request provenance time requires timezone")
        return value


class ReviewRecord(StrictModel):
    review_version: str = Field(pattern="^t10-1\\.0$")
    request: dict
    request_sha256: str
    request_provenance: RequestProvenance
    source: SourceRef | None
    candidate_task_id: str | None = None
    strata: list[str] = Field(min_length=1)
    challenge_tags: list[str]
    reviews: list[Review] = Field(min_length=1)
    final: FinalReview

    @model_validator(mode="after")
    def request_contract(self):
        request = TaskRequest.model_validate(self.request)
        if self.request_sha256 != _request_hash(request):
            raise ValueError("request SHA256 mismatch")
        if self.source is None and (request.mode.value != "retrieve_by_name" or
                                    self.final.kind != "non_success" or
                                    self.final.expected_error_code != "source_not_found" or
                                    self.candidate_task_id is not None):
            raise ValueError("source-free gold requires name-only source-not-found result")
        if self.source is None and self.request_provenance.kind != "external_user_input":
            raise ValueError("name-only input needs external intake provenance")
        if self.final.kind == "recipe" and (self.source is None or not self.candidate_task_id):
            raise ValueError("recipe gold requires source and live teacher candidate")
        return self

    @field_validator("strata")
    @classmethod
    def known_strata(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value) or set(value) - STRATA:
            raise ValueError("unknown or repeated stratum")
        return value


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _request_hash(request: TaskRequest) -> str:
    encoded = json.dumps(request.model_dump(mode="json"), ensure_ascii=False,
                         sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _span_valid(span: Span, text: str) -> bool:
    return span.end > span.start and text[span.start:span.end] == span.quote


def _paths(labels: list[MetricLabel], expected: set[str], text: str) -> bool:
    observed = [label.field_path for label in labels]
    return (len(observed) == len(set(observed)) and set(observed) == expected and
            all(all(_span_valid(span, text) for span in label.evidence) for label in labels))


def _metric_paths(output: dict, route: str) -> dict[str, set[str]]:
    ingredients = output["ingredients"] if route == "layered" else output["recipe"]["ingredients"]
    steps = output["steps"] if route == "layered" else output["recipe"]["tasks"]
    groups = output.get("continuous_groups", []) if route == "layered" else output["recipe"].get(
        "continuous_groups", [],
    )
    step_key = "steps" if route == "layered" else "tasks"
    return {
        "ingredient_entities": {f"ingredients[{index}].name" for index in range(len(ingredients))},
        "quantity_units": {f"ingredients[{index}].quantity" for index in range(len(ingredients))},
        "durations": {f"{step_key}[{index}].duration_seconds" for index in range(len(steps))},
        "critical_edges": {f"{step_key}[{index}].dependencies[{dep}]"
                           for index, step in enumerate(steps)
                           for dep in range(len(step.get("dependencies", [])))},
        "continuous_groups": {f"continuous_groups[{index}]" for index in range(len(groups))},
    }


def _disagreements(reviews: list[Review]) -> set[str]:
    if len(reviews) < 2:
        return set()
    disagreements = set()
    for field in ("critical_edges", "continuous_groups"):
        values = [set(getattr(review, field)) for review in reviews]
        for item in set.union(*values) - set.intersection(*values):
            disagreements.add(f"{field}:{item}")
    return disagreements


def _arbitrated_disagreements(record: ReviewRecord) -> set[str]:
    metrics = record.final.metrics
    final_values = {
        "critical_edges": {item.normalized_value for item in metrics.critical_edges},
        "continuous_groups": {item.normalized_value for item in metrics.continuous_groups},
    }
    resolved = set()
    for item in record.final.resolutions:
        if item.code != "critical_disagreement" or item.decision not in {"retain", "drop"}:
            continue
        field, separator, value = item.field_path.partition(":")
        if not separator or field not in final_values:
            continue
        present = value in final_values[field]
        if (item.decision == "retain" and present) or (item.decision == "drop" and not present):
            resolved.add(item.field_path)
    return resolved


def _issue(code: str, detail: str = "") -> dict:
    return {"code": code, "detail": detail[:160]}


def _live_attempt_matches(conn: sqlite3.Connection, task_id: str,
                          ref: SourceRef, candidate: dict) -> bool:
    """Require a locally recorded successful LIVE answer behind the envelope."""
    table = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='teacher_attempts'").fetchone()
    if table is None:
        return False
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(teacher_attempts)")}
    if "transport_mode" not in columns:
        return False
    ids = candidate.get("attempt_ids")
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 100 or
            any(type(item) is not int or item < 1 for item in ids) or len(set(ids)) != len(ids)):
        return False
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(f"SELECT * FROM teacher_attempts WHERE id IN ({placeholders})", ids).fetchall()
    if len(rows) != len(ids):
        return False
    found_answer = False
    try:
        line_protocol = candidate.get("prompt_version") in {
            "t08-1.2-line", "t08-1.3-line-schema", "t08-1.4-line-evidence",
            "t08-1.5-line-coupled", "t08-1.6-line-duration-guide"}
        if candidate.get("evidence_protocol") != ("line_quote_v1" if line_protocol else None):
            return False
        raw_text = None
        if line_protocol:
            from .teacher import TeacherConfig, _sampling, prompt_hash
            from .teacher_line_evidence import (
                require_coupled_fields,
                require_evidence_arrays,
                resolve_line_evidence,
            )

            source = conn.execute("SELECT raw_text FROM sources WHERE source_id=? AND version=?",
                                  (ref.source_id, ref.source_version)).fetchone()
            if source is None:
                return False
            raw_text = source["raw_text"]
        for row in rows:
            if (row["task_id"] != task_id or row["transport_mode"] != "LIVE" or
                    row["source_id"] != ref.source_id or row["source_version"] != ref.source_version or
                    row["raw_hash"] != ref.raw_hash or row["clean_hash"] != ref.clean_hash or
                    row["route"] != candidate["route"] or row["model"] != candidate["model"] or
                    row["revision"] != candidate["model_revision"] or
                    row["prompt_version"] != candidate["prompt_version"] or
                    row["prompt_hash"] != candidate["prompt_hash"] or
                    json.loads(row["sampling_json"]) != candidate["sampling"]):
                return False
            answer = row["answer_content"]
            if row["status_code"] == 200 and row["error_code"] is None and answer is not None:
                usage = json.loads(row["usage_json"])
                parsed = strict_completion_json(answer)
                if line_protocol:
                    sampling = json.loads(row["sampling_json"])
                    config = TeacherConfig(provider=row["provider"], model=row["model"],
                                           revision=row["revision"], route=row["route"],
                                           prompt_version=row["prompt_version"],
                                           evidence_protocol="line_quote_v1",
                                           temperature=sampling.get("temperature"),
                                           max_tokens=sampling.get("max_tokens"),
                                           model_digest=sampling.get("model_digest"),
                                           local_base_url=("http://127.0.0.1:11434" if
                                                           row["provider"] == "ollama" else
                                                           "http://127.0.0.1:8000/v1"))
                    config.validate()
                    if (row["prompt_hash"] != prompt_hash(config) or
                            sampling != _sampling(config)):
                        return False
                    if row["prompt_version"] in {"t08-1.5-line-coupled",
                                                 "t08-1.6-line-duration-guide"}:
                        require_coupled_fields(parsed, row["route"])
                    elif row["prompt_version"] == "t08-1.4-line-evidence":
                        require_evidence_arrays(parsed, row["route"])
                    parsed = resolve_line_evidence(parsed, raw_text)
                if (row["answer_sha256"] == hashlib.sha256(answer.encode()).hexdigest() and
                        parsed == candidate["output"] and
                        row["response_model"] == candidate["response_model"] and
                        candidate["usage"] == {
                            "input_token_count": usage["prompt_tokens"],
                            "output_token_count": usage["completion_tokens"],
                        }):
                    found_answer = True
    except (KeyError, TypeError, ValueError, RecursionError):
        return False
    return found_answer


def _audit_one(record: ReviewRecord, conn: sqlite3.Connection, clean_by_source: dict,
               seen: set[tuple[str, str | int]]) -> list[dict]:
    issues = []
    request = TaskRequest.model_validate(record.request)
    ref = record.source
    key = (ref.source_id, ref.source_version) if ref else ("request", record.request_sha256)
    if key in seen:
        issues.append(_issue("duplicate_gold_input"))
    seen.add(key)
    if record.request_provenance.kind == "self_authored_fixture":
        issues.append(_issue("self_authored_fixture"))
    source_text = ""
    candidate = None
    if ref is not None:
        source = conn.execute("SELECT * FROM sources WHERE source_id=? AND version=?", key).fetchone()
        if source is None:
            return issues + [_issue("source_missing")]
        source_text = source["raw_text"]
        clean = clean_by_source.get(key)
        if (source["content_hash"] != ref.raw_hash or
                hashlib.sha256(source_text.encode()).hexdigest() != ref.raw_hash or
                (request.mode.value == "extract_text" and request.text != source_text) or
                (clean is None and (ref.clean_hash is not None or ref.family_id != source["family_id"])) or
                (clean is not None and (clean["clean_hash"] != ref.clean_hash or
                                        clean["family_id"] != ref.family_id or
                                        hashlib.sha256(clean["clean_text"].encode()).hexdigest() != ref.clean_hash))):
            issues.append(_issue("source_provenance_mismatch"))
        if ("self-authored" in source["license_basis"].lower() and
                record.request_provenance.kind != "self_authored_fixture"):
            issues.append(_issue("self_authored_fixture"))
        if record.final.kind == "recipe" and clean is None:
            issues.append(_issue("recipe_clean_missing"))
        if record.candidate_task_id is not None:
            task = conn.execute("""
                SELECT t.mode,t.pipeline_version,g.payload_json FROM tasks t
                JOIN stages g ON g.task_id=t.task_id AND g.layer='labeled' AND g.status='succeeded'
                WHERE t.task_id=? AND t.source_id=? AND t.source_version=?
            """, (record.candidate_task_id, *key)).fetchone()
            if task is None or not task["pipeline_version"].startswith("t08-") or task["mode"] != ref.mode:
                issues.append(_issue("live_candidate_missing"))
            else:
                candidate = json.loads(task["payload_json"])["label"]
                if (candidate.get("provider_mode") != "LIVE" or
                        candidate.get("candidate_version") != "t08-1.0" or
                        candidate.get("source_id") != ref.source_id or
                        candidate.get("source_version") != ref.source_version or
                        candidate.get("raw_hash") != ref.raw_hash or
                        candidate.get("clean_hash") != ref.clean_hash):
                    issues.append(_issue("simulated_or_mismatched_candidate"))
                if (candidate.get("provider_mode") == "LIVE" and
                        not _live_attempt_matches(conn, record.candidate_task_id, ref, candidate)):
                    issues.append(_issue("live_candidate_missing"))
        elif record.final.kind == "recipe":
            issues.append(_issue("live_candidate_missing"))
    strata = set(record.strata)
    if ref is None:
        if strata - {"insufficient", "unseen_name"} or "insufficient" not in strata:
            issues.append(_issue("stratum_inapplicable", "name-only source-free case"))
    else:
        if ("insufficient" in strata) != (record.final.expected_status == "insufficient_information"):
            issues.append(_issue("stratum_inapplicable", "insufficient stratum/status mismatch"))
        if "normal" in strata and record.final.kind != "recipe":
            issues.append(_issue("stratum_inapplicable", "normal requires one recipe"))
        if "continuous" in strata and (record.final.kind != "recipe" or
                                       not record.final.metrics.continuous_groups):
            issues.append(_issue("stratum_inapplicable", "continuous needs reviewed group evidence"))
    reviewers = [review.reviewer_id for review in record.reviews]
    if len(reviewers) != len(set(reviewers)):
        issues.append(_issue("duplicate_reviewer"))
    if any(not review.independent for review in record.reviews):
        issues.append(_issue("review_not_independent"))
    if record.final.decision != "approved" or not any(
        review.decision == "approved" for review in record.reviews
    ):
        issues.append(_issue("not_approved_by_humans"))
    if any(review.reviewed_at > record.final.adjudicated_at for review in record.reviews):
        issues.append(_issue("adjudication_before_review"))
    required_resolutions = _disagreements(record.reviews)
    resolved = _arbitrated_disagreements(record)
    resolution_keys = {(item.code, item.field_path) for item in record.final.resolutions}
    if required_resolutions - resolved or len(resolution_keys) != len(record.final.resolutions):
        issues.append(_issue("critical_disagreement_unresolved", ",".join(sorted(required_resolutions - resolved))))
    if any(item.arbitrated_at < max(review.reviewed_at for review in record.reviews)
           for item in record.final.resolutions):
        issues.append(_issue("arbitration_before_reviews"))
    if any(item.arbitrated_at > record.final.adjudicated_at for item in record.final.resolutions):
        issues.append(_issue("arbitration_after_adjudication"))
    if record.final.kind == "recipe":
        route, output = record.final.route, record.final.output
        if output != (candidate or {}).get("output") and not any(review.field_errors for review in record.reviews):
            issues.append(_issue("correction_unexplained"))
        try:
            parsed = DirectOutput.model_validate(output) if route == "direct" else LayeredOutput.model_validate(output)
            recipe = (convert_direct(source_text, parsed) if route == "direct"
                      else convert_layered(source_text, parsed))
            envelope = {"candidate_version": "t08-1.0", "status": "pending_t09_t10_review",
                        "training_eligible": False, "route": route, "raw_hash": ref.raw_hash,
                        "output": output, "converted_recipe": recipe.model_dump(mode="json")}
            semantic = validate_candidate(source_text, envelope)
            if semantic["status"] == "label_invalid":
                issues.append(_issue("canonical_semantic_invalid"))
            elif semantic["status"] == "review_required":
                unresolved = {(item["code"], item["field_path"]) for item in semantic["issues"]} - {
                    (item.code, item.field_path) for item in record.final.resolutions
                }
                if unresolved:
                    issues.append(_issue("semantic_review_unresolved", str(sorted(unresolved))))
            expected = _metric_paths(output, route)
            metrics = record.final.metrics
            if any(not _paths(getattr(metrics, field), paths, source_text)
                   for field, paths in expected.items()):
                issues.append(_issue("metric_annotations_incomplete"))
        except (ValueError, TypeError, KeyError, ValidationError):
            issues.append(_issue("canonical_contract_invalid"))
    elif (record.final.metrics.ingredient_entities or record.final.metrics.quantity_units or
          record.final.metrics.durations or record.final.metrics.critical_edges or
          record.final.metrics.continuous_groups):
        issues.append(_issue("non_success_has_recipe_metrics"))
    if (record.final.kind == "non_success" and ref is not None and
            not record.final.insufficient_evidence):
        issues.append(_issue("non_success_evidence_missing"))
    if any(not _span_valid(span, source_text)
           for span in record.final.insufficient_evidence):
        issues.append(_issue("insufficient_evidence_mismatch"))
    for note in record.final.metrics.unsupported_additions:
        if any(not _span_valid(span, source_text) for span in note.evidence):
            issues.append(_issue("metric_evidence_mismatch", note.field_path))
    for review in record.reviews:
        for note in review.field_errors:
            if any(not _span_valid(span, source_text) for span in note.evidence):
                issues.append(_issue("review_evidence_mismatch", note.field_path))
    return issues


def _coverage_summary(checked: list[dict]) -> tuple[list[dict], Counter, int, list[dict]]:
    accepted = [item for item in checked if not item["issues"]]
    counts = Counter(tag for item in accepted for tag in item["strata"])
    double = sum(item["double_reviewed"] for item in accepted)
    gaps = []
    if not 300 <= len(accepted) <= 500:
        gaps.append(_issue("gold_size_out_of_range", f"{len(accepted)} accepted; need 300–500"))
    if STRATA - counts.keys():
        gaps.append(_issue("strata_missing", ",".join(sorted(STRATA - counts.keys()))))
    if double < math.ceil(len(accepted) * 0.2):
        gaps.append(_issue("double_review_shortfall", f"{double}/{math.ceil(len(accepted) * 0.2)}"))
    if any(item["issues"] for item in checked):
        gaps.append(_issue("invalid_review_records", str(len(checked) - len(accepted))))
    return accepted, counts, double, gaps


def audit(database: Path, t06_manifest: Path, clean_file: Path, records_file: Path) -> tuple[dict, list[dict]]:
    """Audit external declarations; never infer that a person reviewed a record."""
    if not database.is_file():
        raise ValueError("T03 database does not exist")
    manifest = json.loads(t06_manifest.read_text(encoding="utf-8"))
    if (hashlib.sha256(clean_file.read_bytes()).hexdigest() !=
            manifest["files"]["clean.jsonl"]["sha256"]):
        raise ValueError("T06 clean artifact hash mismatch")
    clean_rows = _read_jsonl(clean_file)
    if len(clean_rows) != manifest["files"]["clean.jsonl"]["count"]:
        raise ValueError("T06 clean artifact count mismatch")
    clean_by_source = {(item["source_id"], item["source_version"]): item for item in clean_rows}
    if len(clean_by_source) != len(clean_rows):
        raise ValueError("duplicate T06 clean source")
    review_bytes = records_file.read_bytes()
    rows = [json.loads(line) for line in review_bytes.splitlines() if line]
    conn = sqlite3.connect(f"file:{quote(str(database.resolve()))}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    checked = []
    seen: set[tuple[str, str | int]] = set()
    try:
        for index, row in enumerate(rows, 1):
            try:
                record = ReviewRecord.model_validate(row)
                issues = _audit_one(record, conn, clean_by_source, seen)
                checked.append({"line": index,
                                "source_id": record.source.source_id if record.source else None,
                                "source_version": record.source.source_version if record.source else None,
                                "request_sha256": record.request_sha256,
                                "strata": record.strata, "double_reviewed": len(record.reviews) >= 2,
                                "distinct_reviewer_count": len({r.reviewer_id for r in record.reviews}),
                                "issues": issues,
                                "record_sha256": hashlib.sha256(json.dumps(
                                    row, sort_keys=True, ensure_ascii=False,
                                ).encode()).hexdigest()})
            except (ValidationError, TypeError, ValueError, KeyError) as error:
                checked.append({"line": index, "source_id": None, "source_version": None,
                                "request_sha256": None,
                                "strata": [], "double_reviewed": False, "distinct_reviewer_count": 0,
                                "issues": [_issue("review_record_invalid", str(error))],
                                "record_sha256": None})
    finally:
        conn.close()
    accepted, counts, double, gaps = _coverage_summary(checked)
    report = {"review_version": REVIEW_VERSION, "t06_version": manifest["version"],
              "review_records_sha256": hashlib.sha256(review_bytes).hexdigest(),
              "submitted_records": len(rows), "accepted_records": len(accepted),
              "double_reviewed": double, "required_double_reviews": math.ceil(len(accepted) * 0.2),
              "stratum_counts": dict(sorted(counts.items())), "gaps": gaps,
              "ready_to_freeze": not gaps, "actual_human_review_verified": False}
    return report, checked


def freeze(database: Path, t06_manifest: Path, clean_file: Path, records_file: Path,
           output_root: Path, version: str) -> dict:
    if not VERSION.fullmatch(version):
        raise ValueError("invalid gold version")
    report, checked = audit(database, t06_manifest, clean_file, records_file)
    if not report["ready_to_freeze"]:
        raise ValueError("gold freeze blocked: " + ",".join(item["code"] for item in report["gaps"]))
    reviewed_bytes = records_file.read_bytes()
    if hashlib.sha256(reviewed_bytes).hexdigest() != report["review_records_sha256"]:
        raise ValueError("review records changed after audit")
    rows = [json.loads(line) for line in reviewed_bytes.splitlines() if line]
    output_root.mkdir(parents=True, exist_ok=True)
    target = output_root / version
    target.mkdir()
    gold = []
    exclusion = []
    for row, item in zip(rows, checked):
        gold.append({"request": row["request"], "request_sha256": row["request_sha256"],
                     "source": row["source"], "strata": row["strata"],
                     "challenge_tags": row["challenge_tags"], "final": row["final"],
                     "review_record_sha256": item["record_sha256"]})
        exclusion.append({"request_sha256": row["request_sha256"],
                          "source_id": row["source"]["source_id"] if row["source"] else None,
                          "source_version": row["source"]["source_version"] if row["source"] else None,
                          "family_id": row["source"]["family_id"] if row["source"] else None,
                          "raw_hash": row["source"]["raw_hash"] if row["source"] else None,
                          "clean_hash": row["source"]["clean_hash"] if row["source"] else None})
    for name, content in (("gold.jsonl", gold), ("exclusion.jsonl", exclusion)):
        with (target / name).open("w", encoding="utf-8", newline="\n") as stream:
            for item in content:
                stream.write(json.dumps(item, sort_keys=True, ensure_ascii=False) + "\n")
    manifest = {**report, "version": version, "source_review_sha256":
                report["review_records_sha256"], "t06_manifest_sha256":
                hashlib.sha256(t06_manifest.read_bytes()).hexdigest(), "files": {
                    name: {"count": len(gold), "sha256": hashlib.sha256((target / name).read_bytes()).hexdigest()}
                    for name in ("gold.jsonl", "exclusion.jsonl")},
                "purpose": "evaluation_only_no_training_or_rag_answers"}
    (target / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    return manifest
