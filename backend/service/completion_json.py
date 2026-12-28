"""Strict JSON object decoding for local inference and baseline evaluation."""

import json
import math


def strict_completion_json(raw: str | bytes) -> dict:
    """Reject ambiguous keys and non-finite values in both local JSON layers."""
    def unique_object(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate local completion key")
        return result

    def finite_number(text):
        number = float(text)
        if not math.isfinite(number):
            raise ValueError("non-finite local completion number")
        return number

    result = json.loads(raw, object_pairs_hook=unique_object,
                        parse_constant=finite_number, parse_float=finite_number)
    if not isinstance(result, dict):
        raise ValueError("completion is not a JSON object")
    return result
