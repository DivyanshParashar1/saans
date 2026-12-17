"""Facilities, health workers, caregivers (the mother), children and consents."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import Field, field_validator

from saans.ids import new_id, utcnow
from saans.models.base import Item, Model
from saans.models.enums import (
    ConditionCode,
    ConditionSource,
    ConsentMethod,
    FacilityType,
    FollowUpOutcome,
    Language,
    MoDiagnosis,
    Relation,
    RiskClass,
    Sex,
    Title,
    WorkerRole,
)


def normalize_phone(v: str | None) -> str | None:
    """Indian numbers in E.164: '98xxxxxxxx' or '098…' or '+91 98…' → '+9198…'."""
    if v is None:
        return None
    digits = "".join(ch for ch in v if ch.isdigit())
    if v.strip().startswith("+"):
        return "+" + digits
    digits = digits.lstrip("0")
    if len(digits) == 10:
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    raise ValueError(f"not a valid phone number: {v!r}")


class Place(Model):
    village: str | None = None
    block: str | None = None
    district: str
    state: str


class Facility(Item):
    facility_id: str = Field(default_factory=new_id)
    type: FacilityType
    name: str
    name_hi: str
    place: Place
    referral_facility_id: str | None = None
    has_icu: bool = False
    phone: str | None = None

    _phone = field_validator("phone")(normalize_phone)


class HealthWorker(Item):
    worker_id: str  # = Cognito user `sub`
    phone: str
    name: str
    name_hi: str | None = None
    title: Title = Title.NONE
    role: WorkerRole
    facility_id: str
    language_pref: Language = Language.HI
    photo_key: str | None = None  # S3 key, MOs only
    active: bool = True
    last_login_at: datetime | None = None

    _phone = field_validator("phone")(normalize_phone)


class Caregiver(Item):
    caregiver_id: str = Field(default_factory=new_id)
    phone: str  # lookup key on "Find child"; not unique (families share phones)
    alt_phone: str | None = None
    name: str
    name_hi: str | None = None
    relation: Relation = Relation.MOTHER
    place: Place
    language_pref: Language = Language.HI
    dialect: str | None = None
    active_consent_id: str | None = None
    registered_by_worker_id: str
    registered_at_facility_id: str

    _phone = field_validator("phone", "alt_phone")(normalize_phone)


class Condition(Model):
    code: ConditionCode
    source: ConditionSource
    added_at: datetime = Field(default_factory=utcnow)
    added_by_worker_id: str | None = None
    source_visit_id: str | None = None


class VisitBrief(Model):
    visit_id: str
    date: date
    age_months: int
    risk_class: RiskClass | None = None
    diagnosis: MoDiagnosis | None = None
    outcome: FollowUpOutcome | None = None


class HistorySummary(Model):
    """Denormalised on the child so the assessment agent reads history in one call."""

    visit_count: int = 0
    last_visit_id: str | None = None
    last_visit_at: datetime | None = None
    last_class: RiskClass | None = None
    last_diagnosis: MoDiagnosis | None = None
    last_outcome: FollowUpOutcome | None = None
    episodes_12m: dict[RiskClass, int] = Field(default_factory=dict)
    admissions: int = 0
    recent: list[VisitBrief] = Field(default_factory=list)  # newest first, at most 5


class Child(Item):
    child_id: str = Field(default_factory=new_id)
    caregiver_id: str
    name: str
    name_hi: str | None = None
    sex: Sex
    date_of_birth: date
    dob_estimated: bool = False
    home_facility_id: str | None = None
    conditions: list[Condition] = Field(default_factory=list)
    history_summary: HistorySummary = Field(default_factory=HistorySummary)

    def age_months(self, on: date) -> int:
        months = (on.year - self.date_of_birth.year) * 12 + on.month - self.date_of_birth.month
        if on.day < self.date_of_birth.day:
            months -= 1
        if months < 0:
            raise ValueError("date is before the child's date of birth")
        return months

    def condition_codes(self) -> set[ConditionCode]:
        return {c.code for c in self.conditions}

    def add_condition(self, condition: Condition) -> bool:
        """Adds a condition once. Returns False if the child already has it."""
        if condition.code in self.condition_codes():
            return False
        self.conditions.append(condition)
        return True


class ConsentScopes(Model):
    care_record: bool  # needed to run the visit and keep history
    training_use: bool = False
    audio_recording: bool = False
    follow_up_contact: bool = False


class Consent(Item):
    caregiver_id: str
    consent_id: str = Field(default_factory=new_id)
    child_ids: list[str]
    scopes: ConsentScopes
    version: str  # version of the consent text shown
    language: Language = Language.HI
    method: ConsentMethod
    given_at: datetime = Field(default_factory=utcnow)
    witness_worker_id: str
    withdrawn_at: datetime | None = None

    @property
    def active(self) -> bool:
        return self.withdrawn_at is None

    def allows_training(self) -> bool:
        return self.active and self.scopes.training_use
