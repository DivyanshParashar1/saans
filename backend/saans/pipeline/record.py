"""Pure logic of the training copy (docs/DATA_MODEL.md section 4): scrubbing, coarsening, record building.

No AWS calls here, so everything is unit-testable. The Lambda in ``deidentify.py`` does the I/O.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from saans.models.enums import SuggestionStatus
from saans.models.events import SuggestionEvent
from saans.models.people import Caregiver, Child
from saans.models.visit import Findings, Visit

RECORD_VERSION = 1
KEY_PREFIX = "training/deidentified/visits"

# Indian mobile numbers: optional +91 / 91 / 0, then 10 digits starting 6-9 (ASCII or Devanagari digits),
# with an optional single space or dash in the middle.
_PHONE = re.compile(r"(?<![\w])(?:(?:\+|00)?91[\s-]?|0)?[6-9६-९][\d][\d\s-]{7,11}\d(?![\w])")
_MIN_TOKEN = 3


def hmac_key(secret: str, value: str) -> str:
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def season(d: date) -> str:
    """India: winter Dec-Feb, summer Mar-May, monsoon Jun-Sep, post-monsoon Oct-Nov."""
    m = d.month
    if m in (12, 1, 2):
        return "winter"
    if m in (3, 4, 5):
        return "summer"
    if m in (6, 7, 8, 9):
        return "monsoon"
    return "post-monsoon"


def _terms(values: Iterable[str | None]) -> list[str]:
    """Each full name plus its words of 3+ characters, longest first (so 'Kavita Devi' goes before 'Kavita')."""
    out: set[str] = set()
    for v in values:
        if not v or not v.strip():
            continue
        v = v.strip()
        out.add(v)
        out.update(t for t in re.split(r"[\s,.\-]+", v) if len(t) >= _MIN_TOKEN)
    return sorted(out, key=len, reverse=True)


class Scrubber:
    def __init__(self, names: Iterable[str | None], places: Iterable[str | None] = ()):
        self._names = self._compile(_terms(names))
        self._places = self._compile(_terms(places))

    @staticmethod
    def _compile(terms: list[str]) -> re.Pattern | None:
        return re.compile("|".join(re.escape(t) for t in terms), re.IGNORECASE) if terms else None

    def __call__(self, text: str | None) -> str | None:
        if text is None:
            return None
        text = _PHONE.sub("[PHONE]", text)
        if self._names:
            text = self._names.sub("[NAME]", text)
        if self._places:
            text = self._places.sub("[PLACE]", text)
        return text

    def deep(self, value: Any) -> Any:
        if isinstance(value, str):
            return self(value)
        if isinstance(value, list):
            return [self.deep(v) for v in value]
        if isinstance(value, dict):
            return {k: self.deep(v) for k, v in value.items()}
        return value


def scrubber_for(child: Child, caregiver: Caregiver) -> Scrubber:
    return Scrubber(
        names=[child.name, child.name_hi, caregiver.name, caregiver.name_hi],
        places=[caregiver.place.village, caregiver.place.block],
    )


def findings_out(f: Findings) -> dict[str, dict[str, Any]]:
    """Flat ``{label: {value, source}}`` using the same labels as suggestions; no worker IDs or timestamps."""
    out: dict[str, dict[str, Any]] = {}
    for name in ("breath_rate", "spo2", "pulse", "temp_c", "weight_kg", "cough_days", "chest_indrawing"):
        m = getattr(f, name)
        if m is not None:
            out[name] = {"value": m.value, "source": m.source.value}
    for group in ("danger_signs", "red_flags", "infant_signs"):
        for sign, m in sorted(getattr(f, group).items(), key=lambda kv: kv[0].value):
            out[f"{group}.{sign.value}"] = {"value": m.value, "source": m.source.value}
    return out


def _suggestions(events: Iterable[Any], scrub: Scrubber) -> list[dict[str, Any]]:
    sugg = [e for e in events if isinstance(e, SuggestionEvent) and e.status != SuggestionStatus.SUGGESTED]
    return [
        {
            "label": s.label,
            "value": scrub.deep(s.value),
            "quote": scrub(s.quote),
            "status": s.status.value,
        }
        for s in sorted(sugg, key=lambda s: s.event_id)
    ]


def _rules(v: Visit, scrub: Scrubber) -> dict[str, Any] | None:
    r = v.rules
    if r is None:
        return None
    return {
        "riskClass": r.risk_class.value,
        "firedRules": [
            {"order": h.order, "id": h.id, "reasonEn": scrub(h.reason_en), "reasonHi": scrub(h.reason_hi)}
            for h in r.fired_rules
        ],
        "discussWithMo": r.discuss_with_mo,
        "cautionReason": scrub(r.caution_reason),
        "rulesVersion": r.rules_version,
    }


def _assessment(v: Visit, scrub: Scrubber) -> dict[str, Any] | None:
    a = v.assessment
    if a is None:
        return None
    return {
        "protocolCondition": scrub(a.protocol_condition),
        "nurseExplanation": scrub(a.nurse_explanation),
        "moNote": scrub(a.mo_note),
        "familyHi": [scrub(t) for t in a.family_hi],
        "careHi": [scrub(t) for t in a.care_hi],
        "escalations": [{"code": e.code.value, "reasonEn": scrub(e.reason_en)} for e in a.escalations],
        "modelId": a.model_id,
        "promptVersion": a.prompt_version,
        "fallbackUsed": a.fallback_used,
    }


def prior_history(v: Visit, others: Iterable[Visit]) -> list[dict[str, Any]]:
    """Earlier assessed visits of the same child, oldest first. No dates, no IDs."""
    earlier = sorted(
        (o for o in others if o.visit_id < v.visit_id and o.visit_id != v.visit_id and o.rules is not None),
        key=lambda o: o.visit_id,
    )
    return [
        {
            "riskClass": o.rules.risk_class.value,
            "moDiagnosis": o.mo_review.diagnosis.value if o.mo_review else None,
            "followUpOutcome": o.follow_up.outcome.value if o.follow_up and o.follow_up.outcome else None,
            "ageMonths": o.age_months,
        }
        for o in earlier
    ]


def record_key(secret: str, visit_id: str) -> str:
    return hmac_key(secret, visit_id)


def s3_key(visit_date: date, key: str) -> str:
    return f"{KEY_PREFIX}/dt={visit_date.isoformat()}/{key}.json"


def build_record(
    visit: Visit,
    child: Child,
    caregiver: Caregiver,
    events: Iterable[Any],
    others: Iterable[Visit],
    secret: str,
) -> dict[str, Any]:
    scrub = scrubber_for(child, caregiver)
    mo = visit.mo_review
    fu = visit.follow_up
    return {
        "recordVersion": RECORD_VERSION,
        "recordKey": record_key(secret, visit.visit_id),
        "childKey": hmac_key(secret, child.child_id),
        "ageMonths": visit.age_months,
        "sex": child.sex.value,
        "district": caregiver.place.district,
        "month": visit.visit_date.strftime("%Y-%m"),
        "season": season(visit.visit_date),
        "transcript": scrub(visit.complaint.transcript) if visit.complaint else None,
        "suggestions": _suggestions(events, scrub),
        "findings": findings_out(visit.findings),
        "rules": _rules(visit, scrub),
        "assessment": _assessment(visit, scrub),
        "moDiagnosis": mo.diagnosis.value if mo else None,
        "disposition": mo.disposition.value if mo else None,
        "followUpOutcome": fu.outcome.value if fu and fu.outcome else None,
        "priorHistory": prior_history(visit, others),
    }
