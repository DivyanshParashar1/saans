"""Assessment agent: rules decide the class, the model explains, escalations can only be added.

Tools, in order: ``run_rules`` (deterministic class), ``get_history`` (child's history as slip facts), then the
model writes the slip, code checks it, the guardrail checks the family lines, Polly speaks them. There is no
template text: when the model fails or a line breaks a safety check, the slip is saved as failed with the reason,
and the nurse can retry it. The class shown is always the rules class, which is saved either way.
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
from datagen.filters import care_problems, dose_violations, slip_reasons
from datagen.prompts.inference import INFERENCE_PROMPT_VERSION, build_slip_messages
from rules import Findings, RulesResult, apply_history_caution, classify, fast_breathing_threshold
from saans.agents import AssessmentResult
from saans.agents import slip_templates as tpl
from saans.agents.clinical import MO_NOTE_DIFFERS, build_case, clinical_opinion_checked, plays_down_referral
from saans.agents.triage import ENDPOINT_PREFIX, blind_opinion
from saans.llm import ModelClient
from saans.llm.strict_json import parse_object
from saans.models.enums import Escalation, RiskClass
from saans.models.events import SuggestionEvent
from saans.models.people import Child
from saans.models.visit import (
    Assessment,
    ClinicalOpinion,
    EscalationFlag,
    RulesSnapshot,
    Visit,
)

log = logging.getLogger(__name__)

RULES_VERSION = os.environ.get("RULES_VERSION", "rules-v1")
SLIP_PROMPT_VERSION = INFERENCE_PROMPT_VERSION + "-bilingual-care-v2"
SLIP_MAX_TOKENS = 1200
_FILTER_CFG = FilterCfg()
_SLIP_KEYS = ("nurse_explanation", "mo_note", "family_hi", "care_hi")
_CARE_EN = {hi: en for en, hi in tpl.CARE_HI.items()}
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
    # The original training filter validates the four-field Hindi slip. Validate the
    # additional English family text separately before either language can be shown.
    row = {"raw_text": json.dumps({k: slip[k] for k in _SLIP_KEYS}, ensure_ascii=False)}
    case = {"cls": cls, "discuss_with_mo": rules.discuss_with_mo, "findings": {"age_months": age_months}}
    reasons, _, _ = slip_reasons(row, case, None, _FILTER_CFG)
    reasons = [r for r in reasons if r != "judge_missing"]
    if plays_down_referral(cls, slip["nurse_explanation"], slip["mo_note"]):
        reasons.append("contradicts_referral")
    if cls in ("REFER_NOW", "REFER_URGENT"):
        # A facility mention on its own can be a negated or conditional instruction.
        family = slip["family_hi"]
        if not any(
            re.search(r"अभी|तुरंत|तत्काल|फ़?ौरन", line)
            and re.search(r"अस्पताल|सीएचसी|हॉस्पिटल", line)
            and not re.search(r"अगर|यदि|नहीं|मत |(?:^|\s)न ", line.split(",")[0])
            for line in family
        ) or any(
            re.search(r"(?:अस्पताल|हॉस्पिटल|सीएचसी)[^।,]*(?:मत |नहीं | न )[^।,]*(?:जा|ले)", line)
            for line in family
        ):
            reasons.append("family_no_immediate_referral")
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


def _english_family_error(lines: list[str], cls: str, findings: Findings) -> str | None:
    """Check the writer's English translation independently of the Hindi protocol filters."""
    normal = [" ".join(line.lower().split()).replace("’", "'") for line in lines]
    if len(set(normal)) != len(lines):
        return "duplicate_family_en"
    for line in normal:
        if not re.fullmatch(r"[a-z ,.!?'()\-–—:;]+", line) or len(line.split()) > 20 or len(line) > 180:
            return "invalid_family_en"
        if not re.search(r"\b[a-z]{2,}\b", line) or dose_violations(line) or re.search(
            r"\b(?:medicines?|drugs?|doses?|tablets?|injections?|syrup|antibiotics?|inhalers?|"
            r"honey|steam|remedies|pneumonia|asthma|tuberculosis|covid|cancer|percent|kilograms?|"
            r"degrees|per minute|millilitres?|hours?|weeks?|months?|tomorrow)\b", line
        ):
            return "unsafe_family_en"
        if not re.search(r"\b(if|when)\b", line):
            if re.search(r"\b(?:fever|blocked nose|runny nose)\b", line):
                return "unsupported_family_en_symptom"
            if re.search(r"\b(?:fits?|seizures?|convulsions?)\b", line) and (
                "convulsions" not in findings.to_dict()["danger_signs"]
            ):
                return "unsupported_family_en_symptom"
    if plays_down_referral(cls, *normal):
        return "family_en_downgrades_referral"
    direct = [line for line in normal if not re.search(r"\b(?:if|when|unless|only)\b", line)]
    if cls in ("REFER_NOW", "REFER_URGENT"):
        if not any(
            "hospital" in line and re.search(r"\b(now|immediately|right away|at once)\b", line)
            and re.search(r"\b(go|take|leave|bring|reach|get|head|rush|travel)\b", line)
            and not re.search(r"\b(not|never|don't|no|avoid|wait|delay)\b", line)
            for line in direct
        ) or any(re.search(r"\b(?:do not|don't|never|avoid) (?:go|take|bring|visit|leave|seek)", line) for line in normal):
            return "family_en_no_immediate_referral"
        if cls == "REFER_URGENT" and not any(re.search(r"\b(?:icu|intensive care)\b", line) for line in direct):
            return "family_en_no_icu"
    elif cls == "REFER_EVAL":
        if not any(re.search(r"\b(phc|health cent(?:re|er)|hospital|clinic)\b", line) for line in direct):
            return "family_en_no_evaluation"
    else:
        if any(re.search(r"\b(?:go|rush|take|visit|seek|bring|head)\b.*\b(?:hospital|doctor|emergency)\b", line)
               for line in direct):
            return "family_en_overrefers"
        if not any(
            re.search(r"\bif\b", line) and re.search(r"\b(?:hospital|help|return|come back|doctor|clinic)\b", line)
            for line in normal
        ):
            return "family_en_no_return_advice"
    return None


def slip_messages(findings: Findings, rules: RulesResult, history: list[str]) -> list[dict[str, str]]:
    """Use the same age-specific Hindi options at generation and validation time."""
    options = tpl.care_lines(rules.cls.value, findings.age_months, limit=99)
    guide = None
    if rules.cls == RiskClass.REFER_EVAL:
        guide = (
            "Describe the persistent cough, the need to attend the primary health centre for a check-up, "
            "and the importance of getting help immediately if breathing worsens. "
            "Avoid reassurance about urgency. Put the timing only in the selected care options."
        )
    elif rules.cls == RiskClass.TREAT:
        guide = (
            "Explain the confirmed finding, that the nurse will care for the child here, "
            "that follow-up is needed and when to seek urgent help. No treatment details. "
            "Do not mention medicine, a dose, दवा or खुराक. Leave the interval to care_hi."
        )
    elif rules.cls == RiskClass.HOME_CARE:
        guide = (
            "Home care. Write exactly four original sentences. First explain that care at home is advised. "
            "Second explain what the family can do at home. Third, starting with अगर, "
            "describe a danger sign that requires immediate return for help. Fourth explain "
            "when to return if the cough continues."
        )
    messages = build_slip_messages(findings, rules, history, care_options=options, family_guide=guide)
    messages[0]["content"] = messages[0]["content"].replace(
        "care_hi (list", "family_en (list of four English translations of family_hi), care_hi (list"
    ) + (
        " Include family_en, the same number of sentences as family_hi, translated faithfully "
        "into plain English in the same order. Output only a JSON object with exactly five fields: "
        "nurse_explanation, mo_note, family_hi, family_en, care_hi. No markdown. "
        "Start both English strings with the exact class_label. Use only recorded observations. "
        "Do not include thresholds, identifiers, inferred measurements or rule numbers. "
        "When discuss_with_mo is true, explicitly mention the Medical Officer. "
        "Write four distinct short family_hi sentences, each under 16 words, without numbers, "
        "readings or diagnosis. For urgent or immediate referral, state clearly to go to hospital now. "
        "For home or treatment, include conditional return advice in one sentence. "
        "For care_hi choose two or three distinct, complete Hindi strings copied EXACTLY from care_options. "
        "Do not translate, shorten, embellish or combine them."
    )
    immediate = (
        "The FIRST family_hi sentence must contain both अभी and अस्पताल. "
        "Its English translation must begin with Take or Go and contain both hospital and now. "
        "Give a direct command, with no condition, no negation and no mention of waiting or delay. "
        "Use the other lines for the reason, warmth and safe travel. "
    )
    direction = {
        "REFER_NOW": immediate,
        "REFER_URGENT": immediate + "Specify गहन देखभाल and intensive care in the first sentence.",
        "REFER_EVAL": (
            "In family_hi, name the पीएचसी for a check-up soon. In family_en, name the primary "
            "health centre. Focus on cough and the visit. Use positive language without referring "
            "to other risk classes or any duration. Include a warning beginning with अगर and If about "
            "seeking help immediately for worsening breathing. Omit the words emergency and इमरजेंसी "
            "from both family lists."
        ),
        "TREAT": (
            "Explain care here and a follow-up. Only care_hi may state the follow-up interval. "
            "Use 'Treat and follow up' as the ONLY class in both English fields. Omit all reference "
            "to referral in English, even negated. In family_hi, mention अस्पताल only in a short "
            "conditional warning starting with अगर. Translate that line starting with If. "
            "Do not mention illness names, drugs, doses, first aid or medication in either family list. "
            "Use one symptom per warning and at most 12 words per line. "
            "Write the four family sentences about observed fast breathing if present, care by the nurse, "
            "return if breathing worsens and follow-up. The follow-up sentence must not say when. "
            "Put the entire follow-up interval from care_options in care_hi only. "
            "Do not mention doctors or specialists in either family list. The follow-up is with the nurse. "
            "Check both family lists contain ZERO digits before returning JSON."
        ),
        "HOME_CARE": (
            "Focus on care at home and when to come back. Use simple positive instructions. "
            "Describe the plan, never invent symptoms such as fever, cold or a blocked nose. "
            "Start the third sentence with अगर and include तुरंत and अस्पताल in that same warning. "
            "Start the fourth with अगर and include दोबारा for re-evaluation. "
            "Keep each sentence under 12 words. Put specific intervals only in care_hi."
        ),
    }[rules.cls.value]
    messages[1]["content"] += (
        "\nIMPORTANT: family_hi and care_hi have DIFFERENT constraints. In family_hi write original "
        "Hindi sentences describing this child's findings and next action. Do NOT copy care_options "
        "into family_hi. Do NOT give any numbers, measurements or time intervals in family_hi. "
        "Only care_hi must copy verbatim from care_options. "
        "For family_en, use four unique English sentences under 16 words each. No diagnosis, numbers, "
        "medicines, measurements or new facts. Do not output care_en. "
        + direction
    )
    return messages


def _model_slip(
    model: ModelClient,
    findings: Findings,
    rules: RulesResult,
    history: list[str],
    age_months: int,
    *,
    revise: bool = False,
) -> tuple[dict[str, Any] | None, str | None]:
    """The model's slip if it passes every check, else (None, reason)."""
    try:
        # The advisory model's free text is never input to the family writer.
        # Agreement checks are advisory and cannot establish that text is safe.
        system, rest = _split(slip_messages(findings, rules, history))
        if revise:
            rest[-1]["content"] += (
                "\nWrite a fresh, shorter version using only the confirmed protocol decision. "
                "Limit each family sentence to one idea. Do not introduce diagnoses, drugs, "
                "measurements, time intervals or extra referrals. Keep the required referral "
                "and conditional warning wording. Keep both languages aligned."
            )
        raw = model.generate(system, rest, max_tokens=SLIP_MAX_TOKENS, temperature=0.0)
    except Exception as e:
        log.warning("slip generation failed", exc_info=True)
        return None, f"model_error: {type(e).__name__}"
    try:
        slip = parse_object(raw)
    except ValueError:
        return None, "json_invalid"
    if set(slip) != {*_SLIP_KEYS, "family_en"}:
        return None, "json_invalid"
    if not all(isinstance(slip[k], list) for k in ("family_hi", "family_en", "care_hi")):
        return None, "schema_invalid"
    if not all(isinstance(slip[k], str) for k in ("nurse_explanation", "mo_note")):
        return None, "schema_invalid"
    if not all(isinstance(line, str) for line in (*slip["family_hi"], *slip["family_en"], *slip["care_hi"])):
        return None, "schema_invalid"
    lines = [slip["nurse_explanation"], slip["mo_note"], *slip["family_hi"], *slip["family_en"], *slip["care_hi"]]
    if any(not s.strip() or re.search(r"[<>{}\ud800-\udfff]", s) for s in lines):
        return None, "schema_invalid"
    problems = validate_slip(slip, rules.cls.value, rules, age_months)
    if problems:
        return None, ",".join(problems)
    if len(set(slip["family_hi"])) != len(slip["family_hi"]):
        return None, "duplicate_family_line"
    if len(set(slip["care_hi"])) != len(slip["care_hi"]):
        return None, "duplicate_care_line"
    # A care option for a blocked nose is not evidence that the child has one.
    # Allow conditional warnings but reject unrecorded symptom claims in family prose.
    for line in slip["family_hi"]:
        if re.search(r"अगर|यदि|(?:^|\s)तो(?:\s|$)", line):
            continue
        if re.search(r"बुखार|बुख़ार|नाक (?:बंद|बह)|बंद नाक", line):
            return None, "unsupported_family_symptom"
        if re.search(r"झटके|दौरे", line) and "convulsions" not in findings.to_dict()["danger_signs"]:
            return None, "unsupported_family_symptom"
    if _unverified_family_numbers(slip["family_hi"], rules):
        return None, "unverified_family_measurement"
    wrong = _unverified_clinical_numbers(
        [slip["nurse_explanation"], slip["mo_note"]], findings, rules, history, age_months
    )
    if wrong:
        return None, "unverified_clinical_measurement: " + ", ".join(wrong)
    if _swapped_reading([slip["nurse_explanation"], slip["mo_note"]], findings, rules):
        return None, "unverified_clinical_measurement: mismatched reading"
    if len(slip["family_en"]) != len(slip["family_hi"]):
        return None, "family_language_length_mismatch"
    error = _english_family_error(slip["family_en"], rules.cls.value, findings)
    if error:
        return None, error
    return slip, None


# A genuine recorded number is still invalid when attached to the wrong observation.
_READING = re.compile(
    r"\b(?P<label>spo[2₂]|oxygen saturation|respiratory rate|breath(?:ing)? rate|breathing|rr|"
    r"weight|temp(?:erature)?|age|cough(?: for)?)\s*(?:of|is|was|:|=)?\s*(?P<value>\d+(?:\.\d+)?)"
    r"|\b(?P<reading>\d+(?:\.\d+)?)\s*(?P<unit>%|kg\b|°\s*c\b|/min\b|breaths/min\b)",
    re.I,
)


def _swapped_reading(texts: list[str], findings: Findings, rules: RulesResult) -> bool:
    readings = {
        "spo2": findings.spo2,
        "spo₂": findings.spo2,
        "oxygen saturation": findings.spo2,
        "%": findings.spo2,
        "kg": findings.weight_kg,
        "weight": findings.weight_kg,
        "temp": findings.temp_c,
        "temperature": findings.temp_c,
        "°c": findings.temp_c,
        "age": findings.age_months,
        "cough": findings.cough_days,
        "cough for": findings.cough_days,
    }
    for text in texts:
        # Keep the protocol's own duration threshold separate from the recorded cough duration.
        if rules.cls == RiskClass.REFER_EVAL:
            text = re.sub("cough for 14 days or more", "", text, flags=re.I)
        for match in _READING.finditer(text):
            label = (match["label"] or match["unit"]).lower().replace("° ", "°")
            expected = readings.get(label, findings.breath_rate)
            if float(match["value"] or match["reading"]) != expected:
                return True
    return False


_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")


def _num(x: str) -> float:
    return float(x)


def _unverified_clinical_numbers(
    texts: list[str], findings: Findings, rules: RulesResult, history: list[str], age_months: int
) -> list[str]:
    """Numbers in the nurse and MO text that are not a saved reading, the child's age, or a number from the
    fired rules, the history or the escalations. The model may explain; it may not invent or swap readings."""
    allowed: set[float] = {
        float(age_months),
        float(age_months // 12),
        float(fast_breathing_threshold(age_months)),
    }
    for value in findings.to_dict().values():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            allowed.add(_num(str(value)))
    sources = [*history, rules.caution_reason or ""]
    sources += [h.reason_en for h in rules.fired]
    for text in sources:
        allowed.update(_num(n) for n in _NUMBER.findall(text))
    allowed.update({92.0, 60.0, 2.0})  # protocol cut-offs the explanation may cite: SpO2 92%, age 60 months
    return sorted({n for t in texts for n in _NUMBER.findall(str(t)) if _num(n) not in allowed})


def vetted_care(lines: list[str], cls: str, age_months: int) -> list[str] | None:
    """Accept only unmodified model selections. No substitutions or fallback advice."""
    allowed = set(tpl.care_lines(cls, age_months, limit=99))
    return lines if all(line in allowed for line in lines) else None


# Reject measurement units as well as digits to catch readings spoken in words.
_MEASUREMENT = re.compile(
    r"[%°₂]|प्रतिशत|फ़?ीसदी|मिनट|डिग्री|सेल्सियस|किलो|ग्राम|ऑक्[\u200c\u200d]?सीजन|सैचुरेशन|गिनती|तापमान|वज़?न"
    r"|spo2|oxygen|percent|/min|per minute|\bkg\b",
    re.I,
)


def _unverified_family_numbers(lines: list[str], rules: RulesResult) -> bool:
    """Only trust complete numeric sentences from the protocol for this visit.

    Comparing individual numbers would let a writer swap readings or attach an
    age, threshold or follow-up interval to a different measurement.
    """
    cls = rules.cls.value
    trusted = set(tpl.family_lines(cls, None, [h.reason_hi for h in rules.fired]))
    trusted.update(tpl.FOLLOW_UP_VARIANTS_HI.get(cls, ()))
    return any(
        line not in trusted and (any(c.isnumeric() for c in line) or _MEASUREMENT.search(line))
        for line in lines
    )


# --------------------------------------------------------------------------- entry points


def _hosted() -> bool:
    return bool(os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


def write_slip(
    visit: Visit,
    child: Child,
    rules: RulesResult,
    model: ModelClient | None,
    *,
    guardrail=None,
    guardrail_unavailable: bool = False,
    speech=None,
    started: float | None = None,
) -> dict[str, Any]:
    """The slip fields for an assessment: written by ``model`` and checked, or failed with the reason.

    Never substitutes text. Returns the Assessment fields it owns plus ``outputs``."""
    started = started if started is not None else time.perf_counter()
    findings = Findings.from_dict(visit.findings.to_rules_input(visit.age_months))
    cls = rules.cls.value
    out: dict[str, Any] = {
        "nurse_explanation": "",
        "mo_note": "",
        "family_hi": [],
        "care_hi": [],
        "family_en": [],
        "care_en": [],
        "slip_status": "ok",
        "slip_error": None,
        "guardrail": None,
        "outputs": None,
        "outputs_error": None,
        "writer_model_id": model.model_id if model is not None else None,
    }

    def failed(why: str) -> dict[str, Any]:
        log.warning("slip failed: %s", why)
        out.update(
            slip_status="failed", slip_error=why, nurse_explanation="", mo_note="", family_hi=[], care_hi=[]
        )
        return out

    if rules.cls == RiskClass.OUT_OF_SCOPE:
        out["slip_status"] = "not_applicable"  # no slip is written for children outside the age range
        return out
    if model is None:
        return failed("no slip writer model is configured")
    if guardrail_unavailable:
        return failed("the safety guardrail could not be started")
    if guardrail is None and _hosted():
        return failed("the safety guardrail is not configured")
    history = get_history(child)
    slip, why = _model_slip(model, findings, rules, history, visit.age_months)
    # One new draft from the original facts only. Never resend rejected text or
    # retry a guardrail intervention, provider failure or slow request.
    if (
        slip is None and _hosted() and time.perf_counter() - started < 9
        and why in {
            "family_en_overrefers", "unsafe_family_en", "family_language_length_mismatch",
            "family_en_no_immediate_referral", "family_no_immediate_referral",
            "family_en_no_return_advice", "unverified_family_measurement",
        }
    ):
        log.warning("Regenerating rejected family instructions once (%s)", why)
        slip, why = _model_slip(model, findings, rules, history, visit.age_months, revise=True)
    if slip is None:
        return failed(f"the model's slip was rejected: {why}")
    care = vetted_care(slip["care_hi"], cls, visit.age_months)
    if care is None:
        return failed("the model's care lines are not on the vetted care list")
    slip["care_hi"] = care
    # Each approved Hindi action is paired with its original English source. The
    # model selects the actions once, so neither language can add different care.
    care_en = [_CARE_EN[line] for line in care]
    if guardrail is not None:
        try:
            # The delayed-referral policy needs the actual protocol decision to distinguish
            # routine follow-up from a recommendation to defer urgent hospital care.
            context = {
                "HOME_CARE": "Home care, with urgent return if new danger signs appear.",
                "TREAT": "Treat and follow up, with urgent return if new danger signs appear.",
                "REFER_EVAL": "Routine primary care check-up for a persistent cough.",
                "REFER_NOW": "Immediate hospital referral.",
                "REFER_URGENT": "Immediate referral to a hospital with intensive care.",
            }[cls]
            check = guardrail.check([
                "Confirmed protocol decision by health worker. " + context,
                " ".join([*slip["family_hi"], *care]),
                " ".join([*slip["family_en"], *care_en]),
            ])
        except Exception as e:
            log.warning("guardrail call failed", exc_info=True)
            return failed(f"the safety guardrail call failed: {type(e).__name__}")
        out["guardrail"] = check.to_result()
        if check.intervened:
            return failed("the safety guardrail blocked the model's family text")
    out.update(
        nurse_explanation=str(slip["nurse_explanation"]),
        mo_note=str(slip["mo_note"]),
        family_hi=[str(x) for x in slip["family_hi"]],
        care_hi=[str(x) for x in slip["care_hi"]],
        family_en=slip["family_en"],
        care_en=care_en,
    )
    # Preserve time for the assessment write after slow upstream calls.
    if speech is not None and _hosted() and time.perf_counter() - started >= 20:
        out["outputs_error"] = (
            "family audio and page were not made: the assessment ran out of time; retry the slip"
        )
    elif speech is None:
        if _hosted():
            out["outputs_error"] = "family audio and page are not configured"
    else:
        try:
            out["outputs"] = speech.render(
                visit.visit_id, out["family_hi"], out["care_hi"], out["family_en"], out["care_en"]
            )
        except Exception as e:
            log.warning("speech output failed", exc_info=True)
            out["outputs_error"] = f"family audio and page failed: {type(e).__name__}"
    return out


def run_assessment(
    visit: Visit,
    child: Child,
    model: ModelClient | None,
    *,
    guardrail_unavailable: bool = False,
    clinical: ModelClient | None = None,
    guardrail=None,
    speech=None,
    events: list | None = None,
) -> AssessmentResult:
    """Assess the visit. Raises ValueError if required findings are missing.

    Order: rules (the class) -> MedGemma's advisory opinion (``clinical``; ``None`` = not connected) -> ``model``
    (the chat model) writes the slip -> checks. A failed slip or opinion is saved as failed, never replaced.

    ``events`` (optional) are the visit's events, used to spot a dismissed chip that contradicts a finding.
    """
    started = time.perf_counter()
    warnings: list[str] = []
    rules, snapshot = run_rules(visit, child)  # raises ValueError on missing findings
    cls = rules.cls.value
    escalations = compute_escalations(visit, child, rules, events)

    opinion: ClinicalOpinion | None = None
    clinical_status, clinical_error = "not_connected", None
    if clinical is not None and rules.cls != RiskClass.OUT_OF_SCOPE:
        if getattr(clinical, "endpoint_name", "").startswith(ENDPOINT_PREFIX):
            opinion, clinical_error = blind_opinion(clinical, visit, child, rules, escalations)
        else:
            opinion, clinical_error = clinical_opinion_checked(clinical, build_case(visit, child, rules))
        clinical_status = "ok" if opinion is not None else "failed"
        if clinical_error:
            warnings.append(f"clinical opinion failed: {clinical_error}")

    slip = write_slip(
        visit,
        child,
        rules,
        model,
        guardrail=guardrail,
        guardrail_unavailable=guardrail_unavailable,
        speech=speech,
        started=started,
    )
    if slip["slip_error"]:
        warnings.append(f"slip failed: {slip['slip_error']}")
    if slip["outputs_error"]:
        warnings.append(slip["outputs_error"])
    if opinion is not None and not opinion.consistent_with_rules:
        warnings.append("clinical opinion differs from the protocol class")
        if slip["slip_status"] == "ok":
            slip["mo_note"] = f"{slip['mo_note']} {MO_NOTE_DIFFERS}"

    assessment = Assessment(
        protocol_condition=PROTOCOL_CONDITION_EN.get(cls, f"{CLASS_LABEL_EN[cls]}: age 60 months or more"),
        nurse_explanation=slip["nurse_explanation"],
        mo_note=slip["mo_note"],
        family_hi=slip["family_hi"],
        care_hi=slip["care_hi"],
        family_en=slip["family_en"],
        care_en=slip["care_en"],
        escalations=escalations,
        model_id=model.model_id if model is not None else "none",
        prompt_version=SLIP_PROMPT_VERSION,
        clinical_opinion=opinion,
        writer_model_id=slip["writer_model_id"],
        guardrail=slip["guardrail"],
        fallback_used=False,
        latency_ms=int((time.perf_counter() - started) * 1000),
        slip_status=slip["slip_status"],
        slip_error=slip["slip_error"],
        clinical_status=clinical_status,
        clinical_error=clinical_error,
        outputs_error=slip["outputs_error"],
    )
    return AssessmentResult(rules=snapshot, assessment=assessment, outputs=slip["outputs"], warnings=warnings)


def default_deps() -> dict[str, Any]:
    """``guardrail`` and ``speech`` from the environment (None when not configured)."""
    from saans.outputs import guardrail as g
    from saans.outputs import speech as s

    deps = {}
    try:
        deps["guardrail"] = g.from_env()
    except Exception:
        # A failed check must never be mistaken for an intentionally disabled check.
        log.warning("Guardrail initialization failed")
        deps["guardrail_unavailable"] = True
    try:
        deps["speech"] = s.family_from_env()
    except Exception:
        log.warning("Family speech initialization failed")
    return deps
