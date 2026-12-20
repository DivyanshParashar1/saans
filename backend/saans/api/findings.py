"""Setting one finding on a visit, by API field name or protocol label.

Accepts camelCase (``breathRate``, ``dangerSigns.convulsions``) and snake_case (``breath_rate``,
``danger_signs.convulsions``, what the intake agent uses as suggestion labels).
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from saans.api.errors import bad_request
from saans.models.enums import DangerSign, FindingSource, InfantSign, RedFlag
from saans.models.visit import Findings, Measured, measurement_error

_SCALARS: dict[str, type] = {
    "breath_rate": int,
    "spo2": int,
    "pulse": int,
    "temp_c": float,
    "weight_kg": float,
    "cough_days": int,
    "chest_indrawing": bool,
}
_GROUPS: dict[str, type] = {"danger_signs": DangerSign, "red_flags": RedFlag, "infant_signs": InfantSign}


def snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", lambda m: "_" + m.group(1).lower(), name).lower()


def parse_label(label: str) -> tuple[str, str | None]:
    """``'dangerSigns.convulsions'`` -> ``('danger_signs', 'convulsions')``; raises 400 if unknown."""
    if not isinstance(label, str) or not label:
        raise bad_request("field is required")
    head, _, sub = label.partition(".")
    head = snake(head)
    if sub:
        enum = _GROUPS.get(head)
        if enum is None:
            raise bad_request(f"unknown finding field: {label}")
        sub = snake(sub)
        try:
            enum(sub)
        except ValueError:
            raise bad_request(f"unknown sign for {head}: {sub}") from None
        return head, sub
    if head not in _SCALARS:
        raise bad_request(f"unknown finding field: {label}")
    return head, None


def coerce(head: str, sub: str | None, value: Any) -> Any:
    kind = bool if sub else _SCALARS[head]
    label = f"{head}.{sub}" if sub else head
    if kind is bool:
        if not isinstance(value, bool):
            raise bad_request(f"{label} must be true or false")
        return value

    def invalid(reason: str):
        return bad_request(f"{label} {reason}", field=label, missing=[label])

    if isinstance(value, bool) or not isinstance(value, int | float):
        raise invalid("must be a number")
    if problem := measurement_error(head, value):
        raise invalid(problem)
    # Reject unrepresentable values before coercion or a DynamoDB write.
    if isinstance(value, int) and value.bit_length() > 426:
        raise invalid("is too large")
    decimal = Decimal(str(value))
    if not -130 <= decimal.adjusted() <= 125 or len(decimal.as_tuple().digits) > 38:
        raise invalid("cannot be stored at this precision")
    if kind is int:
        if value != int(value):
            raise invalid("must be a whole number")
        return int(value)
    return float(value)


def current_measurement(findings: Findings, head: str, sub: str | None) -> Measured | None:
    if sub:
        return getattr(findings, head).get(_GROUPS[head](sub))
    return getattr(findings, head)


def current_value(findings: Findings, head: str, sub: str | None) -> Any:
    m = current_measurement(findings, head, sub)
    return m.value if m else None


def set_finding(
    findings: Findings, label: str, value: Any, source: FindingSource, by: str | None
) -> tuple[str, Any, Any]:
    """Sets the finding; returns ``(snake_label, old_value, new_value)``."""
    head, sub = parse_label(label)
    value = coerce(head, sub, value)
    old = current_value(findings, head, sub)
    measured = Measured(value=value, source=source, by=by)
    if sub:
        getattr(findings, head)[_GROUPS[head](sub)] = measured
    else:
        setattr(findings, head, measured)
    return (f"{head}.{sub}" if sub else head), old, value
