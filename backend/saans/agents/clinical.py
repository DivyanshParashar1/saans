"""MedGemma as a tool: an advisory clinical opinion on a case built by code from stored facts.

The opinion never changes the class or the escalations. It is checked (valid JSON, no medicines or doses) and
flagged ``consistent_with_rules=False`` when it plays down a referral class. Any failure returns None.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from datagen.filters import dose_violations
from rules import RulesResult
from saans.llm import ModelClient
from saans.llm.strict_json import parse_object
from saans.models.enums import RiskClass
from saans.models.people import Child
from saans.models.visit import ClinicalOpinion, Visit

log = logging.getLogger(__name__)

OPINION_MAX_TOKENS = 600
MAX_PRECAUTIONS = 4
MAX_CONDITION_CHARS = 120
MAX_REASONING_CHARS = 600
MAX_PRECAUTION_CHARS = 200

CLINICAL_SYSTEM = (
    "You give an advisory clinical opinion to a village nurse (ANM) in India about a child with cough. "
    "A rules engine has already decided the class; it is final. You are given the case as JSON. "
    "Reply in English with one JSON object only, with exactly these keys: "
    "probable_condition (short string), reasoning (2 to 3 short sentences using only the case facts), "
    "precautions (list of at most 4 short practical precautions for the nurse and family). "
    "Never name a medicine or a dose. Never advise anything that contradicts the referral in the class."
)

_REFER_CLASSES = {RiskClass.REFER_URGENT, RiskClass.REFER_NOW, RiskClass.REFER_EVAL}
_PLAY_DOWN_RE = re.compile(
    r"common\s+cold|\bno\s+pneumonia\b|\bnot\s+(?:a\s+)?pneumonia\b|\bmild\b|nothing\s+serious|"
    r"viral\s+(?:upper\s+)?(?:respiratory|uri\b)|upper\s+respiratory(?:\s+tract)?\s+infection|"
    r"self[- ]limit|no\s+cause\s+for\s+concern|not\s+serious|\bminor\b|\bcough\s+or\s+cold\b|"
    r"\bno (?:need (?:for|to) |immediate |urgent )?(?:a )?(?:refer\w*|hospital\w*|go to (?:the )?hospital)|"
    r"\b(?:hospital\w*|referral) (?:is |can be )?(?:not (?:needed|required|necessary)|unnecessary|delayed)|"
    r"\b(?:avoid|skip|postpone|delay) (?:the )?(?:referral|hospital\w*|going to (?:the )?hospital)|"
    r"\b(?:stay|wait|observe|monitor|manage|treat|rest) (?:the child )?at home\b|"
    r"\b(?:home care|home treatment|wait (?:until|for)|wait and see|do not refer)\b",
    re.IGNORECASE,
)
_MEDICINE_RE = re.compile(
    r"\b(?:medicines?|medications?|drugs?|tablets?|capsules?|syrups?|antibiotics?|antipyretics?|"
    r"bronchodilators?|steroids?|inhalers?|nebuli[sz]ers?|doses?|dosage|injections?)\b",
    re.IGNORECASE,
)

MO_NOTE_DIFFERS = "MedGemma's opinion differs from the protocol class; protocol class stands."


def build_case(visit: Visit, child: Child, rules: RulesResult) -> dict[str, Any]:
    """The JSON case: stored findings with their sources, history facts and the rules result. No chat text."""
    from saans.agents.assessment import get_history  # late import: assessment imports this module

    f = visit.findings
    findings: dict[str, dict[str, Any]] = {}

    def put(name: str, m) -> None:
        if m is not None:
            findings[name] = {"value": m.value, "source": m.source.value}

    for name in ("breath_rate", "spo2", "pulse", "temp_c", "weight_kg", "cough_days", "chest_indrawing"):
        put(name, getattr(f, name))
    for group in ("danger_signs", "red_flags", "infant_signs"):
        for sign, m in sorted(getattr(f, group).items(), key=lambda kv: kv[0].value):
            put(f"{group}.{sign.value}", m)
    return {
        "age_months": visit.age_months,
        "sex": child.sex.value,
        "findings": findings,
        "history": get_history(child),
        "rules": {
            "class": rules.cls.value,
            "fired": [{"id": h.id, "reason_en": h.reason_en} for h in rules.fired],
        },
    }


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _unsafe(text: str) -> bool:
    return bool(dose_violations(text) or _MEDICINE_RE.search(text))


def plays_down_referral(cls: str, *fields: str) -> bool:
    if RiskClass(cls) not in _REFER_CLASSES:
        return False
    # Don't confuse instructions against waiting with advice to postpone referral.
    for field in fields:
        normalized = " ".join(field.lower().split())
        normalized = re.sub(r"\b(?:do not|don't|don’t|never) (?:wait|delay|postpone|skip)\b", "", normalized)
        if _PLAY_DOWN_RE.search(normalized):
            return True
    return False


def clinical_opinion(model: ModelClient, case: dict[str, Any]) -> ClinicalOpinion | None:
    """MedGemma's opinion on ``case``, or None on any failure (never raises)."""
    return clinical_opinion_checked(model, case)[0]


def clinical_opinion_checked(
    model: ModelClient, case: dict[str, Any]
) -> tuple[ClinicalOpinion | None, str | None]:
    """(opinion, None) or (None, why it failed). Never raises; the failure reason is shown to the nurse."""
    started = time.perf_counter()
    try:
        user = f"<case>\n{json.dumps(case, ensure_ascii=False, indent=1, sort_keys=True)}\n</case>\nReturn the JSON."
        raw = model.generate(
            CLINICAL_SYSTEM,
            [{"role": "user", "content": user}],
            max_tokens=OPINION_MAX_TOKENS,
            temperature=0.0,
        )
        try:
            obj = parse_object(raw)
        except ValueError:
            log.warning("clinical opinion: no JSON in the reply")
            return None, "MedGemma returned no JSON"
        condition, reasoning, precautions = (
            obj.get("probable_condition"),
            obj.get("reasoning"),
            obj.get("precautions"),
        )
        if not (
            set(obj) == {"probable_condition", "reasoning", "precautions"}
            and isinstance(condition, str)
            and isinstance(reasoning, str)
            and isinstance(precautions, list)
            and all(isinstance(p, str) for p in precautions)
        ):
            log.warning("clinical opinion: wrong keys or types")
            return None, "MedGemma returned the wrong keys or types"
        # Inspect all fields before shortening or dropping any content for display.
        consistent = not plays_down_referral(case["rules"]["class"], condition, reasoning, *precautions)
        if not condition.strip() or not reasoning.strip() or _unsafe(condition) or _unsafe(reasoning):
            log.warning("clinical opinion: empty or mentions a medicine or dose")
            return None, "MedGemma's opinion was empty or named a medicine or dose"
        condition, reasoning = _clip(condition, MAX_CONDITION_CHARS), _clip(reasoning, MAX_REASONING_CHARS)
        kept = [_clip(p, MAX_PRECAUTION_CHARS) for p in precautions if p.strip() and not _unsafe(p)]
        return ClinicalOpinion(
            probable_condition=condition,
            reasoning=reasoning,
            precautions=kept[:MAX_PRECAUTIONS],
            consistent_with_rules=consistent,
            model_id=getattr(model, "model_id", "unknown"),
            latency_ms=int((time.perf_counter() - started) * 1000),
        ), None
    except Exception as e:
        log.warning("clinical opinion failed", exc_info=True)
        return None, f"MedGemma call failed: {type(e).__name__}"
