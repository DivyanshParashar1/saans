"""One encounter, from "mother taps her child" to the slip, MO review and follow-up.

Index attributes (``referralTo``, ``followUpFacilityId``, ``followUpDue``) are computed from the nested
fields so the GSIs never drift from the data. They are absent (sparse) when there is nothing to index.
"""

from __future__ import annotations

import math
import os
from datetime import date, datetime, timedelta
from typing import Any, Generic, Literal, TypeVar

from pydantic import Field, computed_field

from saans.ids import local_date, new_id, utcnow
from saans.models.base import Item, Model
from saans.models.enums import (
    FOLLOW_UP_DAYS,
    REFERRAL_CLASSES,
    DangerSign,
    Escalation,
    FindingSource,
    FollowUpOutcome,
    InfantSign,
    MoDiagnosis,
    MoDisposition,
    RedFlag,
    ReferralStatus,
    RiskClass,
    VisitStatus,
)

T = TypeVar("T")

# Findings the rules engine cannot run without (age comes from the child's date of birth).
REQUIRED_FINDINGS = ("weight_kg", "temp_c", "spo2", "breath_rate", "cough_days")


def measurement_error(field: str, value: int | float) -> str | None:
    """Input constraints, shared by PATCH and review of older records."""
    if isinstance(value, float) and not math.isfinite(value):
        return "must be finite"
    if value < 0:
        return "must not be negative"
    if field == "spo2" and value > 100:
        return "must be within 0..100"
    if field == "weight_kg" and value == 0:
        return "must be greater than zero"
    return None


class MissingFindings(ValueError):
    """Assessment refused: some protocol facts have no explicit answer yet."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__(f"missing findings: {', '.join(missing)}")


class Measured(Model, Generic[T]):
    """A finding plus where it came from. Only confirmed values are stored in ``Findings``."""

    value: T
    source: FindingSource
    by: str | None = None  # workerId, or None for a device
    at: datetime = Field(default_factory=utcnow)


class Findings(Model):
    breath_rate: Measured[int] | None = None
    spo2: Measured[int] | None = None
    pulse: Measured[int] | None = None
    temp_c: Measured[float] | None = None
    weight_kg: Measured[float] | None = None
    cough_days: Measured[int] | None = None
    chest_indrawing: Measured[bool] | None = None
    # Each sign is recorded as present (True) or explicitly absent (False); missing = not asked yet.
    danger_signs: dict[DangerSign, Measured[bool]] = Field(default_factory=dict)
    red_flags: dict[RedFlag, Measured[bool]] = Field(default_factory=dict)
    infant_signs: dict[InfantSign, Measured[bool]] = Field(default_factory=dict)

    def missing(self, age_months: int) -> list[str]:
        """Protocol facts still unknown. Drives the intake agent's next question."""
        out = [
            name
            for name in REQUIRED_FINDINGS
            if (reading := getattr(self, name)) is None or measurement_error(name, reading.value)
        ]
        if self.chest_indrawing is None:
            out.append("chest_indrawing")
        out += [f"danger_signs.{s.value}" for s in DangerSign if s not in self.danger_signs]
        out += [f"red_flags.{s.value}" for s in RedFlag if s not in self.red_flags]
        if age_months < 2:
            out += [f"infant_signs.{s.value}" for s in InfantSign if s not in self.infant_signs]
        return out

    def to_rules_input(self, age_months: int) -> dict[str, Any]:
        """The dict ``rules.engine.Findings.from_dict`` takes.

        Raises ``MissingFindings`` unless every measurement AND every danger sign, red flag, chest
        indrawing (and, under 2 months, infant sign) has an explicit answer. An unanswered sign must never
        be read as "absent": that could hide a referral.
        """
        missing = self.missing(age_months)
        if missing:
            raise MissingFindings(missing)

        def present(signs: dict) -> list[str]:
            return sorted(k.value for k, m in signs.items() if m.value)

        return {
            "age_months": age_months,
            "weight_kg": self.weight_kg.value,
            "temp_c": self.temp_c.value,
            "spo2": self.spo2.value,
            "breath_rate": self.breath_rate.value,
            "cough_days": self.cough_days.value,
            "chest_indrawing": self.chest_indrawing.value,
            "danger_signs": present(self.danger_signs),
            "red_flags": present(self.red_flags),
            "infant_signs": present(self.infant_signs) if age_months < 2 else [],
        }


class Complaint(Model):
    transcript: str
    language: str = "hi"
    stt_engine: str | None = None
    audio_key: str | None = None  # only with audio consent


class IntakeState(Model):
    missing_facts: list[str] = Field(default_factory=list)
    asked_facts: list[str] = Field(default_factory=list)
    turns: int = 0
    done: bool = False
    language: Literal["en", "hi"] = "en"  # the talking agent's language for this visit
    interrupted: dict[str, int] = Field(default_factory=dict)  # Didi turn event id -> characters heard


class FiredRule(Model):
    order: int
    id: str
    reason_en: str
    reason_hi: str
    source: str


class RulesSnapshot(Model):
    risk_class: RiskClass
    fired_rules: list[FiredRule]
    discuss_with_mo: bool = False
    caution_reason: str | None = None
    rules_version: str

    @classmethod
    def from_engine(cls, result: dict[str, Any], rules_version: str) -> RulesSnapshot:
        """From ``RulesResult.to_dict()``."""
        return cls(
            risk_class=result["class"],
            fired_rules=[FiredRule(**h) for h in result["fired"]],
            discuss_with_mo=result.get("discuss_with_mo", False),
            caution_reason=result.get("caution_reason"),
            rules_version=rules_version,
        )


class EscalationFlag(Model):
    code: Escalation
    reason_en: str


class GuardrailResult(Model):
    action: str  # NONE | GUARDRAIL_INTERVENED
    blocked: list[str] = Field(default_factory=list)


class ClinicalOpinion(Model):
    """MedGemma's advisory opinion. It never changes the class; ``consistent_with_rules`` flags a mismatch."""

    predicted_risk: RiskClass | None = None
    evidence: list[str] = Field(default_factory=list)
    review_checks: list[str] = Field(default_factory=list)
    probable_condition: str
    reasoning: str
    precautions: list[str] = Field(default_factory=list)
    consistent_with_rules: bool = True
    model_id: str
    latency_ms: int | None = None


class Assessment(Model):
    """The rules class is always saved. The slip text is written by the chat model or the slip has failed:
    there is no template text. ``slip_status``: ok | failed | not_applicable (child outside the protocol)."""

    protocol_condition: str
    nurse_explanation: str = ""
    mo_note: str = ""
    family_hi: list[str] = Field(default_factory=list)
    care_hi: list[str] = Field(default_factory=list)
    family_en: list[str] = Field(default_factory=list)
    care_en: list[str] = Field(default_factory=list)
    escalations: list[EscalationFlag] = Field(default_factory=list)
    model_id: str
    prompt_version: str
    guardrail: GuardrailResult | None = None
    fallback_used: bool = False  # legacy records only: template text is never used any more
    latency_ms: int | None = None
    clinical_opinion: ClinicalOpinion | None = None
    writer_model_id: str | None = None  # the model that wrote the slip (``model_id`` is kept for old readers)
    slip_status: str = "failed"  # absence of a verified status must not authorize legacy text
    slip_error: str | None = None  # why the slip failed, shown to the nurse with a retry
    clinical_status: str = "not_connected"  # MedGemma: ok | not_connected | failed
    clinical_error: str | None = None
    outputs_error: str | None = None  # family audio / page failure, shown to the nurse

    def has_verified_slip(self) -> bool:
        if self.slip_status != "ok" or self.fallback_used or not self.writer_model_id:
            return False
        if self.guardrail is None:
            if os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
                return False
        elif self.guardrail.action != "NONE":
            return False
        return (
            4 <= len(self.family_hi) <= 6
            and 2 <= len(self.care_hi) <= 4
            and (
                (not self.family_en and not self.care_en)  # Historical Hindi-only slip.
                or (len(self.family_en) == len(self.family_hi) and len(self.care_en) == len(self.care_hi))
            )
            and all(
                line.strip()
                for line in (
                    self.nurse_explanation, self.mo_note, *self.family_hi, *self.care_hi,
                    *self.family_en, *self.care_en,
                )
            )
        )


class Outputs(Model):
    audio_key: str | None = None
    family_page_key: str | None = None
    qr_expires_at: datetime | None = None


class Referral(Model):
    to_facility_id: str
    to_worker_id: str | None = None
    referred_at: datetime = Field(default_factory=utcnow)
    status: ReferralStatus = ReferralStatus.SENT
    received_at: datetime | None = None


class MoReview(Model):
    mo_worker_id: str
    reviewed_at: datetime = Field(default_factory=utcnow)
    diagnosis: MoDiagnosis
    disposition: MoDisposition
    note: str | None = None


class FollowUp(Model):
    due_date: date
    done_at: datetime | None = None
    outcome: FollowUpOutcome | None = None
    by_worker_id: str | None = None


class Visit(Item):
    visit_id: str = Field(default_factory=new_id)
    child_id: str
    caregiver_id: str
    worker_id: str
    facility_id: str
    started_at: datetime = Field(default_factory=utcnow)
    completed_at: datetime | None = None
    visit_date: date
    status: VisitStatus = VisitStatus.INTAKE
    age_months: int
    consent_id: str | None = None
    training_use: bool = False
    complaint: Complaint | None = None
    intake: IntakeState = Field(default_factory=IntakeState)
    findings: Findings = Field(default_factory=Findings)
    rules: RulesSnapshot | None = None
    assessment: Assessment | None = None
    outputs: Outputs | None = None
    referral: Referral | None = None
    # A protocol referral without a valid destination must never look sent or enter a board index.
    referral_routing: Literal["UNRESOLVED"] | None = None
    mo_review: MoReview | None = None
    follow_up: FollowUp | None = None
    version: int = 0  # optimistic locking: bumped on every save

    def for_display(self) -> Visit:
        """Suppress legacy and rejected slip contents on every API projection, without rewriting history."""
        a = self.assessment
        if a is None:
            return self if self.outputs is None else self.model_copy(update={"outputs": None})
        if a.has_verified_slip():
            return self
        outside = a.slip_status == "not_applicable"
        safe = a.model_copy(
            update={
                "slip_status": "not_applicable" if outside else "failed",
                "slip_error": None if outside else a.slip_error or "No verified model slip is available.",
                "nurse_explanation": "",
                "mo_note": "",
                "family_hi": [],
                "care_hi": [],
                "family_en": [],
                "care_en": [],
                "outputs_error": None,
            }
        )
        return self.model_copy(update={"assessment": safe, "outputs": None})

    # --- GSI attributes (computed, sparse) ---

    @computed_field
    @property
    def referral_to(self) -> str | None:
        if self.referral is None:
            return None
        return f"{self.referral.to_facility_id}#{local_date(self.referral.referred_at).isoformat()}"

    @computed_field
    @property
    def follow_up_facility_id(self) -> str | None:
        return self.facility_id if self.follow_up and self.follow_up.done_at is None else None

    @computed_field
    @property
    def follow_up_due(self) -> str | None:
        return (
            self.follow_up.due_date.isoformat() if self.follow_up and self.follow_up.done_at is None else None
        )

    # --- helpers ---

    @property
    def risk_class(self) -> RiskClass | None:
        return self.rules.risk_class if self.rules else None

    def plan_follow_up(self) -> FollowUp | None:
        """+2 days for TREAT, +5 for HOME_CARE, none otherwise."""
        days = FOLLOW_UP_DAYS.get(self.risk_class) if self.risk_class else None
        if days is None:
            return None
        return FollowUp(due_date=self.visit_date + timedelta(days=days))

    def needs_referral(self) -> bool:
        return self.risk_class in REFERRAL_CLASSES
