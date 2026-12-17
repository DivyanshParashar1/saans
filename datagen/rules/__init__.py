"""Saans Check deterministic rules engine (production engine, also used for data labelling)."""

from rules.engine import (
    CONDITIONS_FOR_CAUTION,
    DANGER_SIGNS,
    INFANT_SIGNS,
    RED_FLAGS,
    Findings,
    RiskClass,
    RuleHit,
    RulesResult,
    apply_history_caution,
    classify,
    fast_breathing_threshold,
)

__all__ = [
    "CONDITIONS_FOR_CAUTION",
    "DANGER_SIGNS",
    "INFANT_SIGNS",
    "RED_FLAGS",
    "Findings",
    "RiskClass",
    "RuleHit",
    "RulesResult",
    "apply_history_caution",
    "classify",
    "fast_breathing_threshold",
]
