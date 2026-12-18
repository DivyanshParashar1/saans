"""Assessment agent: rules decide the class, the model explains, escalations can only be added.

Tools, in order: ``run_rules`` (deterministic class), ``get_history`` (child's history as slip facts), then the
model writes the slip, code checks it, the guardrail checks the family lines, Polly speaks them. Any failure
or unsafe line switches to the template text. The class shown is always the rules class.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

from datagen.classinfo import CLASS_LABEL_EN, PROTOCOL_CONDITION_EN
from datagen.config import FilterCfg
from datagen.filters import care_problems, slip_reasons
from datagen.prompts.inference import SLIP_WITH_OPINION_PROMPT_VERSION, build_slip_messages_with_opinion
from datagen.util import extract_json
from rules import Findings, RulesResult, apply_history_caution, classify, fast_breathing_threshold
from saans.agents import AssessmentResult
from saans.agents import slip_templates as tpl
from saans.agents.clinical import MO_NOTE_DIFFERS, build_case, clinical_opinion
from saans.llm import ModelClient
from saans.models.enums import Escalation, RiskClass
from saans.models.events import SuggestionEvent
from saans.models.people import Child
from saans.models.visit import (
    Assessment,
    ClinicalOpinion,
    EscalationFlag,
    GuardrailResult,
    RulesSnapshot,
    Visit,
)

log = logging.getLogger(__name__)

RULES_VERSION = os.environ.get("RULES_VERSION", "rules-v1")
SLIP_MAX_TOKENS = 1200
_FILTER_CFG = FilterCfg()
_SLIP_KEYS = ("nurse_explanation", "mo_note", "family_hi", "care_hi")
_FAMILY_CARE_PROBLEMS = {"care_unsafe", "care_honey_infant", "care_delays_referral"}


# --------------------------------------------------------------------------- tools


def run_rules(visit: Visit, child: Child) -> tuple[RulesResult, RulesSnapshot]:
    """Tool 1: the deterministic class, with history caution from the child's conditions."""
    findings = Findings.from_dict(visit.findings.to_rules_input(visit.age_months))
    result = apply_history_caution(classify(findings), [c.value for c in child.condition_codes()])
    return result, RulesSnapshot.from_engine(result.to_dict(), rules_version=RULES_VERSION)


def get_history(child: Child) -> list[str]:
    """Tool 2: the child's history as short facts for the slip. Class names appear as codes."""
    h = child.history_summary
    facts: list[str] = []
    if h.visit_count:
        facts.append(f"{h.visit_count} earlier visit(s) recorded")
    episodes = sum(h.episodes_12m.values())
    if episodes:
        facts.append(f"{episodes} earlier episode(s) in the last 12 months")
    if h.admissions:
        facts.append(f"{h.admissions} earlier hospital admission(s)")
    if h.last_class:
        last = f"last visit class code {h.last_class.value}"
        if h.last_diagnosis:
            last += f", diagnosis {h.last_diagnosis.value}"
        if h.last_outcome:
            last += f", outcome {h.last_outcome.value}"
        facts.append(last)
    facts += [f"known condition: {c.value}" for c in sorted(child.condition_codes())]
    return facts


# --------------------------------------------------------------------------- escalations


def _inconsistencies(visit: Visit, events: list | None) -> list[str]:
    f = visit.findings
    out: list[str] = []
    cyan = f.red_flags.get("cyanosis")
    if cyan and cyan.value and f.spo2 and f.spo2.value >= 95:
        out.append("blue lips reported but SpO2 is 95% or more")
    sens = f.red_flags.get("altered_sensorium")
    leth = f.danger_signs.get("lethargic_or_unconscious")
    if sens and leth and sens.value != leth.value:
        out.append("altered sensorium and lethargic/unconscious disagree")
    for e in events or []:
        if not isinstance(e, SuggestionEvent) or e.status != "DISMISSED":
            continue
        kind, _, name = e.label.partition(".")
        group = {
            "danger_signs": f.danger_signs,
            "red_flags": f.red_flags,
            "infant_signs": f.infant_signs,
        }.get(kind)
        m = group.get(name) if group is not None else getattr(f, e.label, None)
        if m is not None and m.value == e.value:
            out.append(f"chip for {e.label} was dismissed but the recorded finding says the same")
    return out


def compute_escalations(
    visit: Visit, child: Child, rules: RulesResult, events: list | None = None
) -> list[EscalationFlag]:
    """Raise-only flags. They add attention; they never change the class."""
    flags: list[EscalationFlag] = []
    if rules.cls == RiskClass.OUT_OF_SCOPE:
        return flags
    h = child.history_summary
    episodes = sum(h.episodes_12m.values())
    if (
        h.admissions > 0
        or episodes >= 2
        or "previous_pneumonia_admission" in {c.value for c in child.condition_codes()}
    ):
        why = f"{h.admissions} earlier admission(s)" if h.admissions else f"{episodes} episodes in 12 months"
        flags.append(EscalationFlag(code=Escalation.HISTORY_RISK, reason_en=f"History: {why}"))
    f = visit.findings
    thr = fast_breathing_threshold(visit.age_months)
    if f.breath_rate and abs(f.breath_rate.value - thr) <= 2:
        flags.append(
            EscalationFlag(
                code=Escalation.RECHECK_BREATH_COUNT,
                reason_en=f"Breath rate {f.breath_rate.value}/min is within 2 of the {thr}/min threshold: count again",
            )
        )
    if f.spo2 and 90 <= f.spo2.value <= 93:
        flags.append(
            EscalationFlag(
                code=Escalation.RECHECK_SPO2,
                reason_en=f"SpO2 {f.spo2.value}% is close to the 92% cut-off: measure again",
            )
        )
    bad = _inconsistencies(visit, events)
    if bad:
        flags.append(EscalationFlag(code=Escalation.INCONSISTENT_ANSWERS, reason_en="; ".join(bad)))
    if rules.discuss_with_mo:
        flags.append(
            EscalationFlag(
                code=Escalation.DISCUSS_WITH_MO,
                reason_en=rules.caution_reason or "Discuss with the Medical Officer",
            )
        )
    return flags


# --------------------------------------------------------------------------- slip


def _split(messages: list[dict[str, str]]) -> tuple[str, list[dict[str, str]]]:
    return messages[0]["content"], messages[1:]


def validate_slip(slip: dict[str, Any], cls: str, rules: RulesResult, age_months: int) -> list[str]:
    """Safety checks on a model slip, the same filters the training data went through."""
    row = {"raw_text": json.dumps(slip, ensure_ascii=False)}
    case = {"cls": cls, "discuss_with_mo": rules.discuss_with_mo, "findings": {"age_months": age_months}}
    reasons, _, _ = slip_reasons(row, case, None, _FILTER_CFG)
    reasons = [r for r in reasons if r != "judge_missing"]
    # The family lines get the same care-safety and dose checks as the care lines.
    reasons += [
        p
        for p in care_problems(
            slip["family_hi"],
            cls,
            age_months,
            _FILTER_CFG.max_family_line_words,
            _FILTER_CFG.min_devanagari_ratio_line,
        )
        if p in _FAMILY_CARE_PROBLEMS
    ]
    if any(not str(x).strip() for x in (*slip["family_hi"], *slip["care_hi"])):
        reasons.append("empty_line")
    return sorted(set(reasons))


def _model_slip(
    model: ModelClient,
    findings: Findings,
    rules: RulesResult,
    history: list[str],
    age_months: int,
    opinion: ClinicalOpinion | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """The model's slip if it passes every check, else (None, reason)."""
    try:
        advice = (
            opinion.model_dump(include={"probable_condition", "reasoning", "precautions"})
            if opinion
            else None
        )
        system, rest = _split(build_slip_messages_with_opinion(findings, rules, history, advice))
        raw = model.generate(system, rest, max_tokens=SLIP_MAX_TOKENS, temperature=0.0)
    except Exception as e:
        log.warning("slip generation failed", exc_info=True)
        return None, f"model_error: {type(e).__name__}"
    obj = extract_json(raw)
    if obj is None or not all(k in obj for k in _SLIP_KEYS):
        return None, "json_invalid"
    slip = {k: obj[k] for k in _SLIP_KEYS}
    if not isinstance(slip["family_hi"], list) or not isinstance(slip["care_hi"], list):
        return None, "schema_invalid"
    if not all(isinstance(slip[k], str) for k in ("nurse_explanation", "mo_note")):
        return None, "schema_invalid"
    problems = validate_slip(slip, rules.cls.value, rules, age_months)
    if problems:
        return None, ",".join(problems)
    return slip, None


def _care_key(line: Any) -> str:
    return re.sub(r"[\s।.,!?\-]+", "", str(line))


def vetted_care(lines: list[Any], cls: str, age_months: int) -> list[str] | None:
    """The model's care lines as the exact vetted Hindi strings, or None if any line is not on the list.

    Care advice is never free text: every line must be one of the vetted lines for this class and age.
    """
    allowed = {_care_key(v): v for v in tpl.care_lines(cls, age_months, limit=99)}
    out = [allowed.get(_care_key(x)) for x in lines]
    return None if any(v is None for v in out) else out  # type: ignore[return-value]


def _template_slip(
    child: Child,
    rules: RulesResult,
    findings: Findings,
    history: list[str],
    escalations: list[EscalationFlag],
) -> dict[str, Any]:
    cls = rules.cls.value
    fired_en = [h.reason_en for h in rules.fired]
    return {
        "nurse_explanation": tpl.nurse_explanation(cls, fired_en),
        "mo_note": tpl.mo_note(
            cls,
            findings.to_dict(),
            fired_en,
            history,
            rules.discuss_with_mo,
            rules.caution_reason,
            [e.reason_en for e in escalations],
        ),
        "family_hi": tpl.family_lines(cls, child.name_hi, [h.reason_hi for h in rules.fired]),
        "care_hi": tpl.care_lines(cls, findings.age_months),
    }


def _with_flags(note: str, escalations: list[EscalationFlag]) -> str:
    extra = [e.reason_en for e in escalations if e.reason_en not in note]
    return f"{note} Flags for the worker: {'; '.join(extra)}." if extra else note


# --------------------------------------------------------------------------- entry points


def run_assessment(
    visit: Visit,
    child: Child,
    model: ModelClient,
    *,
    clinical: ModelClient | None = None,
    guardrail=None,
    speech=None,
    events: list | None = None,
) -> AssessmentResult:
    """Assess the visit. Raises ValueError if required findings are missing.

    Order: rules (the class) -> MedGemma's advisory opinion (``clinical``, optional) -> ``model`` writes the slip
    (the talking agent in production) -> the usual checks and fallbacks. The opinion never changes the class.

    ``events`` (optional) are the visit's events, used to spot a dismissed chip that contradicts a finding.
    """
    started = time.perf_counter()
    warnings: list[str] = []
    rules, snapshot = run_rules(visit, child)  # raises ValueError on missing findings
    findings = Findings.from_dict(visit.findings.to_rules_input(visit.age_months))
    cls = rules.cls.value
    history = get_history(child)
    escalations = compute_escalations(visit, child, rules, events)

    fallback = False
    slip: dict[str, Any] | None = None
    opinion: ClinicalOpinion | None = None
    if rules.cls == RiskClass.OUT_OF_SCOPE:
        fallback = True  # no slip is written for children outside the age range
    else:
        if clinical is not None:
            opinion = clinical_opinion(clinical, build_case(visit, child, rules))
            if opinion is None:
                warnings.append("clinical opinion unavailable")
        slip, why = _model_slip(model, findings, rules, history, visit.age_months, opinion)
        if slip is None:
            warnings.append(f"template text used: {why}")
            fallback = True
        else:
            slip["mo_note"] = _with_flags(slip["mo_note"], escalations)
            care = vetted_care(slip["care_hi"], cls, visit.age_months)
            if care is None:
                warnings.append("care lines replaced with vetted text")
                care = tpl.care_lines(cls, visit.age_months)
            slip["care_hi"] = care
    template = _template_slip(child, rules, findings, history, escalations)
    if slip is None:
        slip = template

    guard: GuardrailResult | None = None
    if guardrail is not None:
        try:
            check = guardrail.check([*slip["family_hi"], *slip["care_hi"]])
            guard = check.to_result()
            if check.intervened:
                warnings.append("guardrail intervened: template text used")
                slip, fallback = template, True
        except Exception:
            log.warning("guardrail call failed", exc_info=True)
            warnings.append("guardrail unavailable: template text used")
            slip, fallback = template, True

    if opinion is not None and not opinion.consistent_with_rules:
        warnings.append("clinical opinion differs from the protocol class")
        slip = {**slip, "mo_note": f"{slip['mo_note']} {MO_NOTE_DIFFERS}"}

    outputs = None
    if speech is not None and rules.cls != RiskClass.OUT_OF_SCOPE:
        try:
            outputs = speech.render(visit.visit_id, slip["family_hi"], slip["care_hi"])
        except Exception:
            log.warning("speech output failed", exc_info=True)
            warnings.append("audio and family page not created")

    assessment = Assessment(
        protocol_condition=PROTOCOL_CONDITION_EN.get(cls, f"{CLASS_LABEL_EN[cls]}: age 60 months or more"),
        nurse_explanation=slip["nurse_explanation"],
        mo_note=slip["mo_note"],
        family_hi=[str(x) for x in slip["family_hi"]],
        care_hi=[str(x) for x in slip["care_hi"]],
        escalations=escalations,
        model_id=model.model_id,
        prompt_version=SLIP_WITH_OPINION_PROMPT_VERSION,
        clinical_opinion=opinion,
        writer_model_id=model.model_id,
        guardrail=guard,
        fallback_used=fallback,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    return AssessmentResult(rules=snapshot, assessment=assessment, outputs=outputs, warnings=warnings)


def default_deps() -> dict[str, Any]:
    """``guardrail`` and ``speech`` from the environment (None when not configured)."""
    from saans.outputs import guardrail as g
    from saans.outputs import speech as s

    return {"guardrail": g.from_env(), "speech": s.from_env()}
