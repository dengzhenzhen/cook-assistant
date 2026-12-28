"""Human-supplied App answer corrections, always followed by a fresh field review."""

from copy import deepcopy

from .app_teacher import _sha, capture_app_text
from .app_teacher_live import _json
from .app_teacher_review import _claims, _duration_diagnostics


def correction_template(sheet: dict) -> dict:
    if sheet["route_result"] != "validated_recipe_draft" or sheet["approval_template"] is None:
        raise ValueError("only non-baseline recipe drafts can be corrected")
    return {"version": "app-teacher-correction-1", "receipt_sha256": sheet["receipt_sha256"],
            "original_capture_sha256": sheet["capture_sha256"], "editor": "", "reason": "",
            "answer": deepcopy(sheet["canonical_answer"])}


def _changes(before, after, path=""):
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(before.keys() | after.keys()):
            field = f"{path}.{key}" if path else key
            if key not in before:
                yield {"path": field, "after": after[key]}
            elif key not in after:
                yield {"path": field, "before": before[key]}
            else:
                yield from _changes(before[key], after[key], field)
    elif isinstance(before, list) and isinstance(after, list):
        for index in range(max(len(before), len(after))):
            field = f"{path}[{index}]"
            if index >= len(before):
                yield {"path": field, "after": after[index]}
            elif index >= len(after):
                yield {"path": field, "before": before[index]}
            else:
                yield from _changes(before[index], after[index], field)
    elif _json(before) != _json(after):
        yield {"path": path, "before": before, "after": after}


def corrected_worksheet(sheet: dict, correction: dict) -> dict:
    template = correction_template(sheet)
    if (not isinstance(correction, dict) or set(correction) != set(template) or
            any(correction[key] != template[key] for key in ("version", "receipt_sha256", "original_capture_sha256"))):
        raise ValueError("correction does not match the original receipt and capture")
    if any(not isinstance(correction[key], str) or not correction[key].strip() or
           "自动草稿" in correction[key] for key in ("editor", "reason")):
        raise ValueError("a named editor and correction reason are required")
    source = {k: v for k, v in sheet["source"].items() if k != "text_sha256"}
    capture = capture_app_text({
        "input_mode": "extract_text", "request_text": source["text"], "source": source,
        "response": {"model": "human-correction", "finish_reason": "stop",
                     "answer_content": _json(correction["answer"])},
    })
    if capture["status"] != "validated_recipe_draft":
        raise ValueError("correction must provide a complete App recipe")
    answer = capture["training_projection"]
    changes = list(_changes(sheet["canonical_answer"], answer))
    if not changes:
        raise ValueError("correction did not change the canonical recipe")
    binding = {"original_capture_sha256": sheet["capture_sha256"],
               "receipt_sha256": sheet["receipt_sha256"], "correction_sha256": _sha(_json(correction)),
               "canonical_answer_sha256": _sha(_json(answer))}
    digest = _sha(_json(binding))
    corrected = {
        **sheet, "capture_sha256": digest, "canonical_answer": answer, "gold_eligible": False,
        "correction": {**binding, "editor": correction["editor"], "reason": correction["reason"],
                       "changes": changes},
        "approval_template": {**sheet["approval_template"], "capture_sha256": digest},
        "field_reviews": [{**fact, "verdict": None, "evidence_quote": None, "note": None}
                          for fact in _claims(capture)],
    }
    corrected["duration_review"] = _duration_diagnostics(corrected)
    return corrected
