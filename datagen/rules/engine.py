"""Deterministic pneumonia/cough triage rules for children aged 0-59 months.

Sources: ICMR Standard Treatment Workflow (severe pneumonia in children) and the
SAANS clinical leaflet (NHM Himachal). Not clinically validated.

All rules are evaluated; the lowest matching ``order`` decides the class and every
hit is returned so the UI can show them. Pure Python, no I/O, no model calls.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

DANGER_SIGNS: frozenset[str] = frozenset(
    {
        "cannot_drink_or_feed",
        "vomits_everything",
        "convulsions",
        "lethargic_or_unconscious",
        "stridor_when_calm",
        "severe_malnutrition",
    }
)
RED_FLAGS: frozenset[str] = frozenset(
    {"gasping_or_irregular_breathing", "cold_hands_and_feet", "altered_sensorium", "cyanosis"}
)
INFANT_SIGNS: frozenset[str] = frozenset({"abnormal_temperature", "reduced_movement"})
CONDITIONS_FOR_CAUTION: frozenset[str] = frozenset(
    {"premature", "heart_disease", "previous_pneumonia_admission", "severe_malnutrition_history"}
)

MAX_AGE_MONTHS_IN_SCOPE = 59  # 60 months or more is out of scope

SIGN_HI: dict[str, str] = {
    "cannot_drink_or_feed": "पी या खा नहीं पा रहा",
    "vomits_everything": "सब कुछ उल्टी कर देता है",
    "convulsions": "झटके (दौरे)",
    "lethargic_or_unconscious": "बहुत सुस्त या बेहोश",
    "stridor_when_calm": "शांत होने पर भी सीटी जैसी आवाज़",
    "severe_malnutrition": "बहुत कुपोषित",
    "gasping_or_irregular_breathing": "हाँफना या अनियमित साँस",
    "cold_hands_and_feet": "हाथ-पैर ठंडे",
    "altered_sensorium": "होश में बदलाव",
    "cyanosis": "होंठ या जीभ नीले",
    "abnormal_temperature": "तापमान असामान्य",
    "reduced_movement": "हरकत कम",
}


class RiskClass(StrEnum):
    REFER_URGENT = "REFER_URGENT"
    REFER_NOW = "REFER_NOW"
    TREAT = "TREAT"
    HOME_CARE = "HOME_CARE"
    REFER_EVAL = "REFER_EVAL"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


@dataclass(frozen=True)
class Findings:
    age_months: int
    weight_kg: float
    temp_c: float
    spo2: int
    breath_rate: int
    cough_days: int
    chest_indrawing: bool = False
    danger_signs: frozenset[str] = field(default_factory=frozenset)
    red_flags: frozenset[str] = field(default_factory=frozenset)
    infant_signs: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        for name, allowed in (
            ("danger_signs", DANGER_SIGNS),
            ("red_flags", RED_FLAGS),
            ("infant_signs", INFANT_SIGNS),
        ):
            value = frozenset(getattr(self, name))
            unknown = value - allowed
            if unknown:
                raise ValueError(f"unknown {name}: {sorted(unknown)}")
            object.__setattr__(self, name, value)
        if self.age_months < 0:
            raise ValueError("age_months must be >= 0")
        if not 0 <= self.spo2 <= 100:
            raise ValueError("spo2 must be within 0..100")
        if self.breath_rate < 0 or self.cough_days < 0:
            raise ValueError("breath_rate and cough_days must be >= 0")
        if self.weight_kg <= 0:
            raise ValueError("weight_kg must be > 0")

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Findings:
        return cls(
            age_months=int(d["age_months"]),
            weight_kg=float(d["weight_kg"]),
            temp_c=float(d["temp_c"]),
            spo2=int(d["spo2"]),
            breath_rate=int(d["breath_rate"]),
            cough_days=int(d["cough_days"]),
            chest_indrawing=bool(d.get("chest_indrawing", False)),
            danger_signs=frozenset(d.get("danger_signs", ())),
            red_flags=frozenset(d.get("red_flags", ())),
            infant_signs=frozenset(d.get("infant_signs", ())),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "age_months": self.age_months,
            "weight_kg": self.weight_kg,
            "temp_c": self.temp_c,
            "spo2": self.spo2,
            "breath_rate": self.breath_rate,
            "cough_days": self.cough_days,
            "chest_indrawing": self.chest_indrawing,
            "danger_signs": sorted(self.danger_signs),
            "red_flags": sorted(self.red_flags),
            "infant_signs": sorted(self.infant_signs),
        }


@dataclass(frozen=True)
class RuleHit:
    order: int
    id: str
    reason_en: str
    reason_hi: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order,
            "id": self.id,
            "reason_en": self.reason_en,
            "reason_hi": self.reason_hi,
            "source": self.source,
        }


@dataclass(frozen=True)
class RulesResult:
    cls: RiskClass
    fired: tuple[RuleHit, ...]
    discuss_with_mo: bool = False
    caution_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "class": self.cls.value,
            "fired": [h.to_dict() for h in self.fired],
            "discuss_with_mo": self.discuss_with_mo,
            "caution_reason": self.caution_reason,
        }


def fast_breathing_threshold(age_months: int) -> int:
    """Breaths/min at or above which breathing is fast for the age (60 for <2 months)."""
    if age_months < 2:
        return 60
    if age_months < 12:
        return 50
    return 40


def _names(signs: Iterable[str]) -> list[str]:
    return sorted(signs)


def _hi(signs: Iterable[str]) -> str:
    return ", ".join(SIGN_HI[s] for s in _names(signs))


def _rule_red_flag(f: Findings) -> RuleHit | None:
    if not f.red_flags:
        return None
    return RuleHit(
        1,
        "R1_RED_FLAG",
        f"Red flag present: {', '.join(_names(f.red_flags))}",
        f"खतरे का संकेत: {_hi(f.red_flags)}",
        "ICMR",
    )


def _rule_young_infant(f: Findings) -> RuleHit | None:
    if f.age_months >= 2:
        return None
    reasons: list[str] = []
    reasons_hi: list[str] = []
    if f.breath_rate >= 60:
        reasons.append(f"breathing {f.breath_rate}/min (60 or more)")
        reasons_hi.append(f"साँस {f.breath_rate} प्रति मिनट")
    if f.chest_indrawing:
        reasons.append("chest indrawing")
        reasons_hi.append("छाती धँसना")
    for sign in ("abnormal_temperature", "reduced_movement"):
        if sign in f.infant_signs:
            reasons.append(sign)
            reasons_hi.append(SIGN_HI[sign])
    for sign in ("cannot_drink_or_feed", "convulsions"):
        if sign in f.danger_signs:
            reasons.append("not feeding" if sign == "cannot_drink_or_feed" else sign)
            reasons_hi.append(SIGN_HI[sign])
    if not reasons:
        return None
    return RuleHit(
        2,
        "R2_YOUNG_INFANT_SBI",
        f"Under 2 months with serious sign ({'; '.join(reasons)}): possible serious bacterial infection",
        f"2 महीने से छोटा शिशु, गंभीर संकेत ({'; '.join(reasons_hi)}): गंभीर जीवाणु संक्रमण की आशंका",
        "SAANS leaflet",
    )


def _rule_danger_sign(f: Findings) -> RuleHit | None:
    if not f.danger_signs:
        return None
    return RuleHit(
        3,
        "R3_DANGER_SIGN",
        f"General danger sign: {', '.join(_names(f.danger_signs))}",
        f"सामान्य खतरे का संकेत: {_hi(f.danger_signs)}",
        "ICMR, SAANS",
    )


def _rule_chest_indrawing(f: Findings) -> RuleHit | None:
    if not f.chest_indrawing:
        return None
    return RuleHit(4, "R4_CHEST_INDRAWING", "Chest indrawing present", "छाती धँस रही है", "SAANS leaflet")


def _rule_low_spo2(f: Findings) -> RuleHit | None:
    if f.spo2 > 92:
        return None
    return RuleHit(
        5,
        "R5_LOW_SPO2",
        f"SpO2 {f.spo2}% is 92% or below",
        f"ऑक्सीजन {f.spo2}% है, यह 92% या कम है",
        "ICMR",
    )


def _rule_fast_breathing(f: Findings) -> RuleHit | None:
    if f.age_months < 2:
        return None  # fast breathing in young infants is rule 2
    threshold = fast_breathing_threshold(f.age_months)
    if f.breath_rate < threshold:
        return None
    return RuleHit(
        6,
        "R6_FAST_BREATHING",
        f"Breathing {f.breath_rate}/min is fast for age {f.age_months} months ({threshold} or more)",
        f"{f.age_months} महीने के बच्चे के लिए साँस {f.breath_rate} प्रति मिनट तेज़ है ({threshold} या अधिक)",
        "ICMR, SAANS leaflet",
    )


_RULES_1_TO_6 = (
    _rule_red_flag,
    _rule_young_infant,
    _rule_danger_sign,
    _rule_chest_indrawing,
    _rule_low_spo2,
    _rule_fast_breathing,
)
_ORDER_TO_CLASS: dict[int, RiskClass] = {
    1: RiskClass.REFER_URGENT,
    2: RiskClass.REFER_NOW,
    3: RiskClass.REFER_NOW,
    4: RiskClass.REFER_NOW,
    5: RiskClass.REFER_NOW,
    6: RiskClass.TREAT,
    7: RiskClass.HOME_CARE,
    8: RiskClass.REFER_EVAL,
}


def classify(f: Findings) -> RulesResult:
    """Evaluate all rules; the lowest matching order sets the class."""
    if f.age_months > MAX_AGE_MONTHS_IN_SCOPE:
        hit = RuleHit(
            0,
            "R0_OUT_OF_SCOPE",
            "Age 60 months or more: not designed for this age, use your usual protocol",
            "यह 60 महीने या उससे बड़े बच्चों के लिए नहीं है, अपना सामान्य प्रोटोकॉल अपनाएँ",
            "Product rule",
        )
        return RulesResult(RiskClass.OUT_OF_SCOPE, (hit,))

    hits = [h for rule in _RULES_1_TO_6 if (h := rule(f)) is not None]
    if not hits:
        if f.cough_days >= 14:
            hits.append(
                RuleHit(
                    8,
                    "R8_PROLONGED_COUGH",
                    f"Cough for {f.cough_days} days (14 or more) with no other sign",
                    f"खाँसी {f.cough_days} दिन से है (14 या अधिक), और कोई संकेत नहीं",
                    "SAANS leaflet",
                )
            )
        else:
            hits.append(
                RuleHit(
                    7,
                    "R7_NO_PNEUMONIA",
                    f"No danger sign or fast breathing; cough {f.cough_days} days (under 14)",
                    f"कोई खतरे का संकेत या तेज़ साँस नहीं; खाँसी {f.cough_days} दिन (14 से कम)",
                    "SAANS leaflet",
                )
            )
    hits.sort(key=lambda h: h.order)
    return RulesResult(_ORDER_TO_CLASS[hits[0].order], tuple(hits))


def apply_history_caution(result: RulesResult, conditions: Iterable[str]) -> RulesResult:
    """TREAT + a listed condition -> still TREAT, but discuss with the Medical Officer.

    Never changes the class (so it can never lower one).
    """
    if result.cls is not RiskClass.TREAT:
        return result
    matched = sorted(set(conditions) & CONDITIONS_FOR_CAUTION)
    if not matched:
        return result
    out = replace(
        result,
        discuss_with_mo=True,
        caution_reason=f"History: {', '.join(matched)}. Treat, discuss with Medical Officer",
    )
    assert out.cls is result.cls
    return out
