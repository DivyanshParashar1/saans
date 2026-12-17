"""JSON schemas for the model outputs."""

from __future__ import annotations

from typing import Any

from datagen.classinfo import BOOL_LABEL_KEYS, LABEL_KEYS

EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        **{k: {"type": ["boolean", "null"]} for k in BOOL_LABEL_KEYS},
        "cough_days": {"type": ["integer", "null"], "minimum": 0, "maximum": 365},
    },
    "required": list(LABEL_KEYS),
    "additionalProperties": False,
}

SLIP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "nurse_explanation": {"type": "string", "minLength": 5},
        "mo_note": {"type": "string", "minLength": 5},
        "family_hi": {"type": "array", "items": {"type": "string", "minLength": 2}, "minItems": 1},
        "care_hi": {"type": "array", "items": {"type": "string", "minLength": 2}, "minItems": 1},
    },
    "required": ["nurse_explanation", "mo_note", "family_hi", "care_hi"],
    "additionalProperties": False,
}

COMPLAINT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"complaint": {"type": "string"}},
    "required": ["complaint"],
}

SLIP_JUDGE_KEYS = ("faithfulness", "class_consistency", "hindi_simplicity", "no_dosing", "care_safety")
SLIP_JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        **{k: {"type": "integer", "minimum": 1, "maximum": 5} for k in SLIP_JUDGE_KEYS},
        "comments": {"type": "string"},
    },
    "required": list(SLIP_JUDGE_KEYS),
}
