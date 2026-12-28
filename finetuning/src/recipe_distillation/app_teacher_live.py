"""Collect paid first-turn App teacher responses from calibrated T06 sources."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from contextlib import ExitStack, contextmanager
from decimal import Decimal
from pathlib import Path

import httpx
from service.deepseek import SYSTEM, AIError, name_only_result, parse_result

from .app_teacher import _sha, capture_app_text, normalize_app_input
from .cost_ledger import PersistentBudget
from .data_store import SENSITIVE_TEXT, DataStore, SourceInput
from .teacher import _calibration_sources

ENDPOINT = "https://api.deepseek.com/chat/completions"
RECEIPT_VERSION = "app-teacher-live-1"
MAX_OUTPUT = 6000
HOWTOCOOK_TITLE = re.compile(r"[ ]{0,3}#[ \t]+(.+?)的做法[ \t]*$")
HOWTOCOOK_SOURCE = re.compile(
    r"https://github\.com/Anduin2017/HowToCook/blob/[a-f0-9]{40}/[^?#]+\Z"
)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _receipt(path: Path, value: dict, *, exclusive: bool = False) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(_json(value) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        if exclusive:
            os.link(temporary, path)
        else:
            os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@contextmanager
def _dispatch_lock(budget: PersistentBudget, claim: Path | None):
    budget.path.parent.mkdir(parents=True, exist_ok=True)
    paths = {budget.path.with_suffix(budget.path.suffix + ".app-teacher.lock").resolve()}
    if claim is not None:
        # Different repair ledgers still serialize against the same initial
        # acquisition. Hold this lock through both reservation and claim.
        paths.add(claim.with_suffix(claim.suffix + ".lock").resolve())
    with ExitStack() as stack:
        for path in sorted(paths):
            lock = stack.enter_context(path.open("a+b"))
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _verify_source_metadata(proof: Path, source: SourceInput, version: int) -> tuple[str, str]:
    # Current live scope is the signed HowToCook set. New publishers need
    # their own verified snapshot and explicit declared license policy.
    try:
        proof_record = json.loads(proof.read_bytes())
        provenance_path = proof.parent / proof_record["t06_provenance_path"]
        provenance = json.loads(provenance_path.read_bytes())
        clean_path = proof.parent / proof_record["clean_file_path"]
        clean_bytes = clean_path.read_bytes()
        files = provenance["files"]
        license_revision = provenance["input_commit"]
        if hashlib.sha256(clean_bytes).hexdigest() != files["clean.jsonl"]["sha256"]:
            raise ValueError("clean source snapshot changed")
        rows = (json.loads(line) for line in clean_bytes.splitlines())
        clean = next(row for row in rows if
                     (row["source_id"], row["source_version"]) == (source.source_id, version))
        snapshot = (proof.parent / proof_record["t06_manifest_path"]).parent / "sources.sqlite"
        snapshot_digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        if snapshot_digest != files["sources.sqlite"]["sha256"]:
            raise ValueError("source metadata snapshot changed")
        with sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
            pinned = db.execute(
                "SELECT url, license_basis FROM sources WHERE source_id=? AND version=?",
                (source.source_id, version),
            ).fetchone()
    except (KeyError, OSError, StopIteration, sqlite3.Error, TypeError, ValueError) as error:
        raise ValueError("missing or mismatched frozen T06 source metadata") from error
    if pinned != (source.url, source.license_basis) or clean["url"] != source.url:
        raise ValueError("source URL or license differs from frozen T06 metadata")
    if (not HOWTOCOOK_SOURCE.fullmatch(source.url) or
            not re.fullmatch(r"[a-f0-9]{40}", license_revision)):
        raise ValueError("source license is outside the verified live publisher scope")
    expected_license = ("Unlicense declared by source repository at "
                        f"https://github.com/Anduin2017/HowToCook/blob/{license_revision}/LICENSE; "
                        f"pinned commit {license_revision}")
    if source.license_basis != expected_license:
        raise ValueError("live acquisition needs a verified license declaration")
    return snapshot_digest, clean["clean_text"]


def _source_title(clean_text: str) -> str:
    # HowToCook's signed source rows use a single leading H1 ending in 的做法.
    heading = HOWTOCOOK_TITLE.fullmatch(next(iter(clean_text.splitlines()), ""))
    if heading is None:
        raise ValueError("signed source has no supported recipe title")
    return heading[1]


def calibrated_source(database: Path, proof: Path, source_id: str, version: int,
                      mode: str = "extract_text") -> dict:
    """Bind the exact App input to the raw source and signed clean version."""
    if not database.is_file() or not proof.is_file() or type(version) is not int or version < 1:
        raise ValueError("a source database and signed T06 proof are required")
    store = DataStore(database)
    try:
        calibrated = _calibration_sources(proof, store)
        row = store.connection.execute("""
            SELECT s.*, g.payload_json
            FROM sources s JOIN tasks t ON t.source_id=s.source_id AND t.source_version=s.version
            JOIN stages g ON g.task_id=t.task_id AND g.layer='clean'
            WHERE s.source_id=? AND s.version=? AND t.pipeline_version LIKE 't05-%'
            AND g.status='succeeded' ORDER BY t.task_id LIMIT 1
        """, (source_id, version)).fetchone()
    finally:
        store.close()
    if row is None:
        raise ValueError("versioned source has no successful T05 clean stage")
    source = SourceInput.model_validate({key: row[key] for key in SourceInput.model_fields})
    clean_hash = _sha(json.loads(row["payload_json"])["text"])
    raw_hash = _sha(source.raw_text)
    if ((source_id, version, clean_hash) not in calibrated or raw_hash != row["content_hash"] or
            SENSITIVE_TEXT.search(source.raw_text)):
        raise ValueError("source does not match calibrated T06 source")
    metadata_snapshot_sha256, clean_text = _verify_source_metadata(proof, source, version)
    input_text = _source_title(clean_text) if mode == "retrieve_by_name" else source.raw_text
    text = normalize_app_input(input_text, mode)
    return {
        "source": {"source_id": source_id, "version": version, "url": source.url,
                   "license_basis": source.license_basis, "origin": "public_licensed", "text": text},
        "raw_source_sha256": raw_hash,
        "clean_source_sha256": clean_hash,
        "calibration_proof_sha256": hashlib.sha256(proof.read_bytes()).hexdigest(),
        "metadata_snapshot_sha256": metadata_snapshot_sha256,
    }


def _payload(model: str, text: str) -> dict:
    # This is the first text-only request made by service.deepseek.complete.
    return {
        "model": model,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
        "response_format": {"type": "json_object"},
        "max_tokens": MAX_OUTPUT,
        "stream": False,
        "thinking": {"type": "disabled"},
    }


def _response(raw: httpx.Response, api_key: str) -> dict:
    if raw.status_code != 200:
        return {"failure": "provider_http_error", "http_status": raw.status_code}
    try:
        data = raw.json()
        choice = data["choices"][0]
        answer = choice["message"]["content"]
        response_id = data["id"]
        model = data["model"]
        finish = choice["finish_reason"]
    except (KeyError, IndexError, TypeError, ValueError):
        return {"failure": "invalid_provider_response", "http_status": 200}
    if (any(not isinstance(value, str) or not value or api_key in value or
            SENSITIVE_TEXT.search(value) for value in (response_id, model, finish, answer))):
        return {"failure": "invalid_provider_response", "http_status": 200}
    result = {"http_status": 200, "response_id": response_id, "model": model, "finish_reason": finish,
              "answer_content": answer, "answer_sha256": _sha(answer)}
    usage = data.get("usage")
    token_keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    if (not isinstance(usage, dict) or
            any(type(usage.get(key)) is not int or usage[key] < 0 for key in token_keys) or
            usage["prompt_tokens"] + usage["completion_tokens"] != usage["total_tokens"]):
        return {**result, "failure": "invalid_provider_usage"}
    return {**result, "usage": {key: usage[key] for key in token_keys}}


def _finalized_path(budget_state: Path, attempt_id: str) -> Path:
    # An export consumes an independently stored acquisition record, not a
    # receipt field supplied by its caller. This assumes a trusted local run
    # directory and filesystem, not a provider-issued digital signature.
    return budget_state.with_suffix(budget_state.suffix + ".app-teacher-finalized") / f"{attempt_id}.json"


def _attempt_id(source: dict, mode: str, payload: dict, *, simulated: bool = False,
                repair_of: dict | None = None, search_link: dict | None = None) -> str:
    bound = source["source"]
    identity = {"source": [bound["source_id"], bound["version"]], "raw": source["raw_source_sha256"],
                "request": payload}
    # Keep existing text acquisition identities replayable.
    if mode != "extract_text":
        identity["input_mode"] = mode
    if repair_of is not None:
        identity["repair_of"] = repair_of
    if search_link is not None:
        identity["search_link"] = search_link
    return f"app-teacher-{'simulated-' if simulated else ''}{_sha(_json(identity))}"


def _reservation_usd(payload: dict, budget: PersistentBudget, input_rate: Decimal,
                     output_rate: Decimal) -> Decimal:
    if not payload["model"].strip() or not all(rate.is_finite() and rate > 0 for rate in (input_rate, output_rate)):
        raise ValueError("the App model and positive USD token prices are required")
    safe_upper_input = len(_json(payload).encode()) + 1024
    bound = (safe_upper_input * input_rate + MAX_OUTPUT * output_rate) / 1_000_000
    return max(Decimal(str(budget.price_usd)), bound)


def collect(database: Path, proof: Path, source_id: str, version: int, model: str, output: Path,
            *, budget: PersistentBudget, allow_paid: bool, api_key: str,
            input_usd_per_million: Decimal, output_usd_per_million: Decimal,
            transport: httpx.BaseTransport | None = None, mode: str = "extract_text",
            initial_receipt: dict | None = None, initial_budget_state: Path | None = None,
            expected_attempt_id: str | None = None) -> dict:
    """Preflight or record one request. Interrupted reservations never redispatch."""
    source = calibrated_source(database, proof, source_id, version, mode)
    payload = _payload(model, source["source"]["text"])
    repair_of = None
    claim = None
    if initial_receipt is not None:
        payload, repair_of = _repair_request(initial_receipt, database, proof, initial_budget_state)
        if initial_receipt["source_binding"] != source or payload["model"] != model:
            raise ValueError("App repair must use the same source and model as the initial request")
    reservation = _reservation_usd(payload, budget, input_usd_per_million, output_usd_per_million)
    simulated = transport is not None
    attempt_id = _attempt_id(source, mode, payload, simulated=simulated, repair_of=repair_of)
    if expected_attempt_id is not None and attempt_id != expected_attempt_id:
        raise ValueError("signed source or request changed after batch planning")
    if repair_of is not None:
        claim = _repair_claim(initial_budget_state, repair_of["attempt_id"], simulated=simulated)
    receipt = {
        "version": RECEIPT_VERSION, "attempt_id": attempt_id, "status": "PREPARED",
        "endpoint": ENDPOINT, "input_mode": mode, "capture_mode": "SIMULATED" if simulated else "HTTPS",
        "source_binding": source, "request_payload": payload, "request_sha256": _sha(_json(payload)),
        "reserved_usd": str(reservation), "training_eligible": False,
    }
    if repair_of is not None:
        receipt["repair_of"] = repair_of
    checkpoint = None if claim is None else {"attempt_id": attempt_id, "repair_of": repair_of}
    return _dispatch_completion(
        receipt, output, budget, allow_paid=allow_paid, api_key=api_key, transport=transport,
        blocked_paths=(database, proof), claim=claim, checkpoint=checkpoint,
        duplicate_message="an App repair was already reserved for this initial response",
    )


def _capture_completion(receipt: dict, response: dict) -> dict:
    source = receipt["source_binding"]["source"]
    followup = receipt.get("request_kind") == "search_followup"
    mode = "extract_text" if followup else receipt["input_mode"]
    capture = capture_app_text({
        "input_mode": mode, "source": source, "request_text": source["text"], "response": response,
    })
    if (followup or receipt.get("repair_of") is not None) and capture["status"] != "validated_recipe_draft":
        raise ValueError("repair_requires_complete_recipe" if not followup else "search_followup_requires_complete_recipe")
    if followup:
        capture["input_mode"] = receipt["input_mode"]
    return capture


def _dispatch_completion(receipt: dict, output: Path, budget: PersistentBudget, *,
                         allow_paid: bool, api_key: str, transport: httpx.BaseTransport | None,
                         blocked_paths: tuple[Path, ...], claim: Path | None, checkpoint: dict | None,
                         duplicate_message: str) -> dict:
    if not allow_paid:
        return receipt
    if not api_key or not api_key.strip() or api_key != api_key.strip():
        raise ValueError("DeepSeek credential is required for live execution")
    attempt_id = receipt["attempt_id"]
    finalized = _finalized_path(budget.path, attempt_id)
    if (output.resolve() in {path.resolve() for path in (*blocked_paths, budget.path)} or
            output.resolve().is_relative_to(finalized.parent.resolve()) or
            (claim is not None and output.resolve().is_relative_to(claim.parent.resolve()))):
        raise ValueError("App receipt output must be separate from its source, budget and finalization files")
    output.parent.mkdir(parents=True, exist_ok=True)
    with _dispatch_lock(budget, claim):
        if output.exists():
            raise ValueError("App teacher receipt already exists")
        state = json.loads(budget.path.read_text(encoding="utf-8")) if budget.path.exists() else {}
        if attempt_id in state.get("reservations", {}):
            raise ValueError("App teacher request already reserved; reconcile previous receipt")
        if claim is not None:
            if claim.exists():
                raise ValueError(duplicate_message)
            _receipt(claim, checkpoint, exclusive=True)
        try:
            budget.reserve(attempt_id, usd=receipt["reserved_usd"],
                           kind="repair" if receipt.get("repair_of") is not None else "initial")
        except ValueError:
            # Budget validation failures precede any write. Preserve the claim
            # when reservation progress is uncertain.
            if claim is not None:
                claim.unlink()
            raise
        _receipt(output, {**receipt, "status": "RESERVED"}, exclusive=True)
    started = time.monotonic()
    try:
        with httpx.Client(timeout=httpx.Timeout(90, connect=15), transport=transport,
                          trust_env=False, follow_redirects=False) as client:
            response = _response(client.post(
                ENDPOINT, headers={"Authorization": "Bearer " + api_key}, json=receipt["request_payload"],
            ), api_key)
    except httpx.HTTPError:
        response = {"failure": "provider_transport_error"}
    receipt.update(status="REJECTED", response=response, latency_ms=round((time.monotonic() - started) * 1000))
    if "failure" not in response:
        try:
            capture = _capture_completion(receipt, response)
        except ValueError as error:
            receipt["validation_error"] = str(error)
        else:
            receipt.update(status="NEEDS_REVIEW", capture=capture)
    _receipt(output, receipt)
    finalized.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _receipt(finalized, {"version": RECEIPT_VERSION, "attempt_id": attempt_id,
                         "capture_mode": receipt["capture_mode"], "receipt_sha256": receipt_sha256(receipt)},
             exclusive=True)
    return receipt


def receipt_sha256(receipt: dict) -> str:
    return _sha(_json(receipt))


def _repair_claim(budget_state: Path, initial_attempt_id: str, *, simulated: bool = False) -> Path:
    original = _finalized_path(budget_state, initial_attempt_id)
    return original.with_suffix(".simulated-repair.json" if simulated else ".repair.json")


def _verify_recorded_response(receipt: dict, database: Path, proof: Path, budget_state: Path,
                              *, repair_payload: dict | None = None, search_payload: dict | None = None,
                              search_link: dict | None = None) -> dict:
    if (receipt.get("version") != RECEIPT_VERSION or
            receipt.get("status") not in {"NEEDS_REVIEW", "REJECTED"} or
            receipt.get("capture_mode") != "HTTPS" or receipt.get("endpoint") != ENDPOINT):
        raise ValueError("only a recorded DeepSeek HTTPS response can enter the review queue")
    source = receipt["source_binding"]["source"]
    mode = receipt["input_mode"]
    verified = calibrated_source(database, proof, source["source_id"], source["version"], mode)
    payload = search_payload or repair_payload or _payload(receipt["request_payload"]["model"], verified["source"]["text"])
    attempt_id = _attempt_id(verified, mode, payload, repair_of=receipt.get("repair_of"), search_link=search_link)
    digest = receipt_sha256(receipt)
    finalized_path = _finalized_path(budget_state, attempt_id)
    if (not finalized_path.is_file() or json.loads(finalized_path.read_bytes()) !=
            {"version": RECEIPT_VERSION, "attempt_id": attempt_id,
             "capture_mode": "HTTPS", "receipt_sha256": digest}):
        raise ValueError("App teacher receipt has no matching finalized HTTPS acquisition")
    reservation = json.loads(budget_state.read_text(encoding="utf-8"))["reservations"].get(attempt_id)
    kind = "repair" if repair_payload is not None else "initial"
    if (verified != receipt["source_binding"] or receipt.get("attempt_id") != attempt_id or
            receipt["request_payload"] != payload or
            reservation != {"calls": 1, "usd": receipt["reserved_usd"],
                            "training_seconds": "0", "kind": kind}):
        raise ValueError("App teacher receipt does not match the signed source and budget reservation")
    response = receipt["response"]
    if (response.get("http_status") != 200 or "failure" in response or
            response.get("finish_reason") != "stop" or not isinstance(response.get("answer_content"), str) or
            response.get("answer_sha256") != _sha(response["answer_content"]) or
            receipt.get("request_sha256") != _sha(_json(payload))):
        raise ValueError("receipt is not a complete App teacher response")
    return response


def _repair_request(initial: dict, database: Path, proof: Path, budget_state: Path | None) -> tuple[dict, dict]:
    if budget_state is None or initial.get("repair_of") is not None or initial.get("input_mode") != "extract_text":
        raise ValueError("App repair requires an initial text extraction and its budget state")
    response = _verify_recorded_response(initial, database, proof, budget_state)
    content = response["answer_content"]
    try:
        name = name_only_result(content)
    except AIError as error:
        raise ValueError("App rejected the name response without requesting a repair") from error
    if name is not None:
        raise ValueError("App name-only response requires search before further model calls")
    try:
        parse_result(content, "text")
    except AIError as error:
        prompt = ("仅修正下面 JSON 的字段类型、ID、任务依赖或资源占用关系，保持原有菜名、食材与烹饪操作。"
                  "不要增加新菜品。程序校验问题：" + error.validation_hint + "\nJSON：" + content)
    else:
        raise ValueError("production App parser did not request a repair")
    return _payload(initial["request_payload"]["model"], prompt), {
        "attempt_id": initial["attempt_id"], "receipt_sha256": receipt_sha256(initial),
        "answer_sha256": response["answer_sha256"],
    }


def verify_app_response(receipt: dict, *, database: Path, proof: Path, budget_state: Path,
                           initial_receipt: dict | None = None, initial_budget_state: Path | None = None) -> dict:
    """Recheck a finalized response without dispatch, mutation, or training approval."""
    repair_payload = None
    if receipt.get("repair_of") is not None:
        if initial_receipt is None:
            raise ValueError("App repair validation requires the finalized initial receipt")
        repair_payload, repair_of = _repair_request(initial_receipt, database, proof, initial_budget_state)
        claim = _repair_claim(initial_budget_state, repair_of["attempt_id"])
        if (repair_of != receipt["repair_of"] or
                initial_receipt["source_binding"] != receipt["source_binding"] or not claim.is_file() or
                json.loads(claim.read_bytes()) != {"attempt_id": receipt["attempt_id"], "repair_of": repair_of}):
            raise ValueError("App repair receipt does not match its initial acquisition")
    return _verify_recorded_response(receipt, database, proof, budget_state, repair_payload=repair_payload)


def revalidate_app_receipt(receipt: dict, *, database: Path, proof: Path, budget_state: Path,
                           initial_receipt: dict | None = None, initial_budget_state: Path | None = None) -> dict:
    """Recheck a finalized response without dispatch, mutation, or training approval."""
    response = verify_app_response(receipt, database=database, proof=proof, budget_state=budget_state,
                                   initial_receipt=initial_receipt, initial_budget_state=initial_budget_state)
    capture = _capture_completion(receipt, response)
    replayed = receipt["status"] == "REJECTED"
    if not replayed and receipt.get("capture") != capture:
        raise ValueError("App teacher receipt changed since validation")
    return {"version": "app-teacher-revalidation-1", "status": "NEEDS_REVIEW",
            "receipt_sha256": receipt_sha256(receipt), "original_status": receipt["status"],
            "capture_sha256": _sha(_json(capture)), "capture": capture,
            "training_eligible": False}


def reviewed_sft_candidate(receipt: dict, review: dict, *, database: Path, proof: Path,
                           budget_state: Path, initial_receipt: dict | None = None,
                           initial_budget_state: Path | None = None) -> dict:
    """Emit a message row only after review; T11 still owns leakage-safe splitting."""
    validation = revalidate_app_receipt(receipt, database=database, proof=proof, budget_state=budget_state,
                                        initial_receipt=initial_receipt, initial_budget_state=initial_budget_state)
    return _reviewed_sft_row(receipt, validation, review)


def _reviewed_sft_row(receipt: dict, validation: dict, review: dict) -> dict:
    capture = validation["capture"]
    digest = validation["receipt_sha256"]
    review_fields = {"receipt_sha256", "reviewer_id", "decision", "reason"}
    if validation["original_status"] == "REJECTED":
        review_fields.add("capture_sha256")
        if review.get("capture_sha256") != validation["capture_sha256"]:
            raise ValueError("approval must bind the newly validated App capture")
    if (set(review) != review_fields or
            review["receipt_sha256"] != digest or review["decision"] != "approve" or
            any(not isinstance(review[field], str) or not review[field].strip()
                for field in ("reviewer_id", "reason"))):
        raise ValueError("a matching approval of recipe semantics is required")
    return {
        "version": "app-teacher-sft-candidate-1", "status": "REVIEWED_PENDING_T11",
        "training_eligible": False, "gold_eligible": False, "receipt_sha256": digest, "review": review,
        "review_scope": "LEGACY_SUMMARY_ONLY", "field_signoff_verified": False,
        "source_id": capture["source"]["source_id"], "source_version": capture["source"]["version"],
        "input_mode": capture["input_mode"], "route_result": capture["status"],
        "request_kind": ("repair" if receipt.get("repair_of") is not None
                         else receipt.get("request_kind", "initial")),
        "request_sha256": capture["request_sha256"], "raw_answer_sha256": capture["raw_answer_sha256"],
        "provider_request_sha256": receipt["request_sha256"],
        "messages": [*receipt["request_payload"]["messages"],
                     {"role": "assistant", "content": _json(capture["training_projection"])}],
    }
