"""Serve the blinded MedGemma adapter. No protocol output or identifying fields enter the prompt."""
from __future__ import annotations

import json
import logging
import time

from datagen.classinfo import CLASS_LABEL_EN
from rules import DANGER_SIGNS, INFANT_SIGNS, RED_FLAGS, RulesResult
from saans.llm import ModelClient
from saans.llm.strict_json import parse_object
from saans.models.people import Child
from saans.models.visit import ClinicalOpinion, EscalationFlag, Visit

log = logging.getLogger(__name__)
ENDPOINT_PREFIX = "saans-medgemma-blind-"
SYSTEM = (
    "Predict the Saans protocol category from a complete synthetic child record for worker review. "
    "Return JSON only: risk (REFER_URGENT, REFER_NOW, REFER_EVAL, TREAT or HOME_CARE), "
    "evidence (list of decisive input field names), checks (list of applicable codes from "
    "RECHECK_BREATH_COUNT, RECHECK_SPO2, INCONSISTENT_ANSWERS, HISTORY_RISK, DISCUSS_WITH_MO). "
    "Only positive signs are listed. No diagnosis or treatment advice."
)
CLASSES = ('REFER_URGENT', 'REFER_NOW', 'REFER_EVAL', 'TREAT', 'HOME_CARE')
CHECKS = {"RECHECK_BREATH_COUNT", "RECHECK_SPO2", "INCONSISTENT_ANSWERS", "HISTORY_RISK", "DISCUSS_WITH_MO"}
SIGNS = DANGER_SIGNS | RED_FLAGS | INFANT_SIGNS
LABELS = {
    "age_months": "Age (months)", "breath_rate": "Breaths/min", "spo2": "SpO₂ (%)",
    "cough_days": "Cough (days)", "chest_indrawing": "Chest indrawing",
    "temp_c": "Temperature (°C)", "weight_kg": "Weight (kg)",
}


def record_for(visit: Visit, child: Child) -> dict:
    facts = visit.findings.to_rules_input(visit.age_months)
    signs = sorted(k for group in ("danger_signs", "red_flags", "infant_signs") for k in facts[group])
    return {
        "age_months": visit.age_months,
        "sex": child.sex.value,
        **{k: facts[k] for k in ("breath_rate", "spo2", "cough_days", "temp_c", "weight_kg", "chest_indrawing")},
        "signs": signs,
        "history": sorted(c.value for c in child.condition_codes()),
    }


def _checked_list(values, allowed):
    if not isinstance(values, list) or not all(isinstance(v, str) and v in allowed for v in values):
        raise ValueError("Unsupported field")
    if len(values) != len(set(values)):
        raise ValueError("Duplicate field")
    return values


def _fact(field, record):
    if field in SIGNS:
        return field.replace("_", " ")
    if field == "signs":
        return "Reported signs: " + (", ".join(s.replace("_", " ") for s in record["signs"]) or "none")
    value = record[field]
    if isinstance(value, bool):
        value = "yes" if value else "no"
    return f"{LABELS[field]}: {value}"


def blind_opinion(model: ModelClient, visit: Visit, child: Child, rules: RulesResult,
                  escalations: list[EscalationFlag]) -> tuple[ClinicalOpinion | None, str | None]:
    started = time.perf_counter()
    try:
        record = record_for(visit, child)
        raw = model.generate(
            SYSTEM, [{"role": "user", "content": json.dumps(record, separators=(",", ":"), allow_nan=False)}],
            max_tokens=100, temperature=0.0,
        )
        obj = parse_object(raw)
        if set(obj) != {"risk", "evidence", "checks"} or obj["risk"] not in CLASSES:
            raise ValueError("Unexpected response")
        evidence = _checked_list(obj["evidence"], set(LABELS) | {"signs"} | (set(record["signs"]) & SIGNS))
        checks = _checked_list(obj["checks"], CHECKS)
        if not evidence:
            raise ValueError("Missing evidence")
        agrees = obj["risk"] == rules.cls.value
        # Never display a contradictory instruction. Preserve the raw class separately for audit.
        label = CLASS_LABEL_EN[obj["risk"]] if agrees else "Different risk assessment · worker review required"
        verified = [e.reason_en for e in escalations if e.code.value in checks]
        return ClinicalOpinion(
            probable_condition=label, reasoning=" · ".join(_fact(k, record) for k in evidence),
            precautions=verified, consistent_with_rules=agrees, model_id=model.model_id,
            predicted_risk=obj["risk"], evidence=evidence, review_checks=checks,
            latency_ms=int((time.perf_counter()-started)*1000),
        ), None
    except Exception as exc:
        log.warning("MedGemma risk prediction rejected (%s)", type(exc).__name__)
        return None, "MedGemma risk assessment unavailable or invalid."
