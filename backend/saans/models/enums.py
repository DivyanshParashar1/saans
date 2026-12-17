"""Code lists shared by the tables, the agents and the API.

Sign codes use the rules engine's exact spelling (``datagen/rules/engine.py``); a test keeps them in step.
"""

from __future__ import annotations

from enum import StrEnum


class FacilityType(StrEnum):
    SUB_CENTRE = "SUB_CENTRE"
    PHC = "PHC"
    CHC = "CHC"
    DISTRICT_HOSPITAL = "DISTRICT_HOSPITAL"


class WorkerRole(StrEnum):
    ANM = "ANM"
    ASHA = "ASHA"
    NURSE = "NURSE"
    MO = "MO"
    DOCTOR = "DOCTOR"
    OTHER = "OTHER"


class Title(StrEnum):
    SISTER = "SISTER"
    DR = "DR"
    SHRI = "SHRI"
    SMT = "SMT"
    NONE = "NONE"


class Language(StrEnum):
    HI = "hi"
    EN = "en"


class Relation(StrEnum):
    MOTHER = "MOTHER"
    FATHER = "FATHER"
    GRANDMOTHER = "GRANDMOTHER"
    OTHER = "OTHER"


class Sex(StrEnum):
    M = "M"
    F = "F"
    OTHER = "OTHER"


class ConditionCode(StrEnum):
    """Known conditions on the child. They can only raise caution (rules engine spelling)."""

    PREMATURE = "premature"
    HEART_DISEASE = "heart_disease"
    PREVIOUS_PNEUMONIA_ADMISSION = "previous_pneumonia_admission"
    SEVERE_MALNUTRITION_HISTORY = "severe_malnutrition_history"


class ConditionSource(StrEnum):
    CAREGIVER_REPORTED = "CAREGIVER_REPORTED"
    HEALTH_RECORD = "HEALTH_RECORD"
    MO_CONFIRMED = "MO_CONFIRMED"
    DERIVED_FROM_VISIT = "DERIVED_FROM_VISIT"


class ConsentMethod(StrEnum):
    VOICE_PICTURE = "VOICE_PICTURE"
    THUMBPRINT = "THUMBPRINT"
    SIGNATURE = "SIGNATURE"


class VisitStatus(StrEnum):
    INTAKE = "INTAKE"
    EXAM = "EXAM"
    REVIEW = "REVIEW"
    ASSESSED = "ASSESSED"
    CLOSED = "CLOSED"
    ABANDONED = "ABANDONED"


class FindingSource(StrEnum):
    COUNTED = "COUNTED"
    DEVICE = "DEVICE"
    MANUAL = "MANUAL"
    WORKER_OBSERVED = "WORKER_OBSERVED"
    CAREGIVER_ANSWER = "CAREGIVER_ANSWER"
    AGENT_SUGGESTED_CONFIRMED = "AGENT_SUGGESTED_CONFIRMED"


class DangerSign(StrEnum):
    CANNOT_DRINK_OR_FEED = "cannot_drink_or_feed"
    VOMITS_EVERYTHING = "vomits_everything"
    CONVULSIONS = "convulsions"
    LETHARGIC_OR_UNCONSCIOUS = "lethargic_or_unconscious"
    STRIDOR_WHEN_CALM = "stridor_when_calm"
    SEVERE_MALNUTRITION = "severe_malnutrition"


class RedFlag(StrEnum):
    GASPING_OR_IRREGULAR_BREATHING = "gasping_or_irregular_breathing"
    COLD_HANDS_AND_FEET = "cold_hands_and_feet"
    ALTERED_SENSORIUM = "altered_sensorium"
    CYANOSIS = "cyanosis"


class InfantSign(StrEnum):
    ABNORMAL_TEMPERATURE = "abnormal_temperature"
    REDUCED_MOVEMENT = "reduced_movement"


class RiskClass(StrEnum):
    REFER_URGENT = "REFER_URGENT"
    REFER_NOW = "REFER_NOW"
    TREAT = "TREAT"
    HOME_CARE = "HOME_CARE"
    REFER_EVAL = "REFER_EVAL"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


REFERRAL_CLASSES = frozenset({RiskClass.REFER_URGENT, RiskClass.REFER_NOW, RiskClass.REFER_EVAL})
FOLLOW_UP_DAYS = {RiskClass.TREAT: 2, RiskClass.HOME_CARE: 5}


class Escalation(StrEnum):
    """What the assessment agent may add on top of the rules. Raise-only: never lowers a class."""

    DISCUSS_WITH_MO = "DISCUSS_WITH_MO"
    RECHECK_BREATH_COUNT = "RECHECK_BREATH_COUNT"
    RECHECK_SPO2 = "RECHECK_SPO2"
    INCONSISTENT_ANSWERS = "INCONSISTENT_ANSWERS"
    HISTORY_RISK = "HISTORY_RISK"


class ReferralStatus(StrEnum):
    NONE = "NONE"
    SENT = "SENT"
    RECEIVED = "RECEIVED"
    ARRIVED = "ARRIVED"
    NOT_ARRIVED = "NOT_ARRIVED"


class MoDiagnosis(StrEnum):
    PNEUMONIA = "PNEUMONIA"
    SEVERE_PNEUMONIA = "SEVERE_PNEUMONIA"
    BRONCHIOLITIS = "BRONCHIOLITIS"
    ASTHMA_WHEEZE = "ASTHMA_WHEEZE"
    TB_SUSPECTED = "TB_SUSPECTED"
    URTI_COLD = "URTI_COLD"
    OTHER = "OTHER"


class MoDisposition(StrEnum):
    ADMITTED = "ADMITTED"
    TREATED_SENT_HOME = "TREATED_SENT_HOME"
    REFERRED_HIGHER = "REFERRED_HIGHER"
    LEFT_AGAINST_ADVICE = "LEFT_AGAINST_ADVICE"
    OTHER = "OTHER"


class FollowUpOutcome(StrEnum):
    BETTER = "BETTER"
    SAME = "SAME"
    WORSE = "WORSE"
    ADMITTED = "ADMITTED"
    DIED = "DIED"
    LOST_TO_FOLLOW_UP = "LOST_TO_FOLLOW_UP"


class EventType(StrEnum):
    TURN = "TURN"
    SUGGESTION = "SUGGESTION"
    AGENT_RUN = "AGENT_RUN"
    GUARDRAIL = "GUARDRAIL"
    EDIT = "EDIT"
    STATUS = "STATUS"


class Speaker(StrEnum):
    AGENT = "AGENT"
    CAREGIVER = "CAREGIVER"
    WORKER = "WORKER"


class SuggestionStatus(StrEnum):
    SUGGESTED = "SUGGESTED"
    CONFIRMED = "CONFIRMED"
    DISMISSED = "DISMISSED"


class AgentName(StrEnum):
    INTAKE = "INTAKE"
    ASSESSMENT = "ASSESSMENT"
