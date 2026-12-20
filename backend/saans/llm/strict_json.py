"""Strict transport checks for model-generated JSON objects."""

import json
import math
from typing import Any


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("duplicate key")
    return out


def _reject_constant(value: str):
    raise ValueError("non-finite number")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite number")
    return number


def parse_object(raw: str) -> dict[str, Any]:
    """Reject surrounding prose, multiple objects and ambiguous keys at any depth."""
    if not isinstance(raw, str):
        raise ValueError("expected JSON text")
    try:
        result = json.loads(
            raw, object_pairs_hook=_unique, parse_constant=_reject_constant, parse_float=_finite_float
        )
    except RecursionError as exc:
        raise ValueError("excessive nesting") from exc
    if not isinstance(result, dict):
        raise ValueError("expected JSON object")
    return result
