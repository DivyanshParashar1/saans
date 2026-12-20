"""Prompts the production app sends to the fine-tuned MedGemma at inference time.

The SFT export uses exactly these builders, so training and serving prompts cannot drift.
Import in the app:  from datagen.prompts.inference import build_extract_messages, build_slip_messages
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from datagen.classinfo import CLASS_LABEL_EN, LABEL_KEYS, PROTOCOL_CONDITION_EN, care_actions
from rules import Findings, RulesResult

INFERENCE_PROMPT_VERSION = "inference-v3"

EXTRACT_SYSTEM = (
    "You extract danger signs from a mother's spoken complaint about her child's cough. "
    "The complaint is Hindi, Hinglish or romanised Hindi from speech-to-text and may have errors. "
    "Reply with one JSON object only, with exactly these keys: " + ", ".join(LABEL_KEYS) + ". "
    "Each sign is true if the mother says it is happening, false if she clearly says it is NOT happening, "
    "and null if she does not mention it. cough_days is the number of days of cough as an integer, or null."
)

SLIP_SYSTEM = (
    "You write the referral slip for a village health worker (ANM) in India. A rules engine has already "
    "decided the class; it is a fixed fact and you must never change it, soften it or argue with it. "
    "Never write a drug name with a dose; if treatment is relevant write exactly 'first dose as per IMNCI chart'. "
    "Reply with one JSON object only with keys: nurse_explanation (2 short English lines), "
    "mo_note (English note for the Medical Officer: findings, the protocol condition, class, rules fired, history), "
    "family_hi (list of 4 to 6 short, simple Hindi sentences in Devanagari for the family: what is happening, "
    "where to go or what to do, danger signs to watch on the way), "
    "care_hi (list of 2 to 4 short Hindi sentences in Devanagari: how to care for the child at home or until "
    "reaching the hospital, chosen ONLY from the care_options in the facts; never a medicine or home remedy)."
)

# What the family lines must and must not say, per class. One source for inference and training-data prompts.
FAMILY_GUIDE = {
    "REFER_URGENT": "Go to the hospital immediately; do not wait; keep the child warm and upright on the way.",
    "REFER_NOW": "Go to the hospital/CHC today, now; name where to go; danger signs to watch on the way.",
    "REFER_EVAL": "Go to the PHC/CHC for a check-up soon; say it is not an emergency; no diagnosis.",
    "TREAT": (
        "The ANM treats the child here at the sub-centre and gives follow-up; care at home and come back on "
        "the follow-up day; ONLY IF danger signs appear (fast or hard breathing, cannot drink, very sleepy, "
        "fits) say 'if ... then go to the hospital immediately'. Do NOT tell the family to go to a doctor or "
        "hospital now."
    ),
    "HOME_CARE": (
        "Home care only; come back if not better in a few days; ONLY IF danger signs appear say 'if ... then "
        "go to the hospital immediately'. Do NOT tell the family to go to a doctor or hospital now."
    ),
}


def build_extract_messages(complaint: str) -> list[dict[str, str]]:
    user = f"Mother's complaint:\n{complaint.strip()}\n\nReturn the JSON."
    return [{"role": "system", "content": EXTRACT_SYSTEM}, {"role": "user", "content": user}]


def _as_dict(findings: Findings | dict[str, Any]) -> dict[str, Any]:
    return findings.to_dict() if isinstance(findings, Findings) else dict(findings)


def render_slip_facts(
    findings: Findings | dict[str, Any],
    rules_result: RulesResult,
    history: Iterable[str],
    *,
    care_options: list[str] | None = None,
) -> str:
    """The machine-readable facts block shared by inference and generation prompts."""
    facts = {
        "findings": _as_dict(findings),
        "rules": {
            "class": rules_result.cls.value,
            "class_label": CLASS_LABEL_EN[rules_result.cls.value],
            "fired_rules": [
                {"order": h.order, "id": h.id, "reason_en": h.reason_en, "source": h.source}
                for h in rules_result.fired
            ],
            "discuss_with_mo": rules_result.discuss_with_mo,
            "protocol_condition": PROTOCOL_CONDITION_EN.get(rules_result.cls.value, ""),
        },
        "care_options": care_options
        if care_options is not None
        else care_actions(rules_result.cls.value, int(_as_dict(findings)["age_months"])),
        "history": sorted(history),
    }
    return json.dumps(facts, ensure_ascii=False, indent=1, sort_keys=True)


def build_slip_messages(
    findings: Findings | dict[str, Any],
    rules_result: RulesResult,
    history: Iterable[str],
    *,
    care_options: list[str] | None = None,
    family_guide: str | None = None,
) -> list[dict[str, str]]:
    facts = render_slip_facts(findings, rules_result, history, care_options=care_options)
    user = (
        "Write the slip for these confirmed facts. The class is fixed; use its class_label wording in both "
        "nurse_explanation and mo_note, and name the protocol_condition in mo_note. "
        "care_hi uses only the care_options.\n"
        f"family_hi rule for this class: {family_guide or FAMILY_GUIDE[rules_result.cls.value]}\n"
        f"<facts>\n{facts}\n</facts>\nReturn the JSON."
    )
    return [{"role": "system", "content": SLIP_SYSTEM}, {"role": "user", "content": user}]


# ---- v4: the slip writer also sees MedGemma's advisory clinical opinion -----------------------------------

SLIP_WITH_OPINION_PROMPT_VERSION = "inference-v4"

OPINION_INSTRUCTION = (
    "The protocol class is final. Use the opinion only to explain; never contradict the class; "
    "never mention medicines."
)


def render_opinion(opinion: dict[str, Any]) -> str:
    """The clinical opinion block: only the three advisory fields, as JSON."""
    keep = {
        "probable_condition": opinion.get("probable_condition", ""),
        "reasoning": opinion.get("reasoning", ""),
        "precautions": list(opinion.get("precautions") or []),
    }
    return json.dumps(keep, ensure_ascii=False, indent=1, sort_keys=True)


def build_slip_messages_with_opinion(
    findings: Findings | dict[str, Any],
    rules_result: RulesResult,
    history: Iterable[str],
    clinical_opinion: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Like ``build_slip_messages`` plus the advisory clinical opinion (omitted when there is none)."""
    messages = build_slip_messages(findings, rules_result, history)
    if clinical_opinion:
        messages[1]["content"] = messages[1]["content"].replace(
            "Return the JSON.",
            f"<clinical_opinion>\n{render_opinion(clinical_opinion)}\n</clinical_opinion>\n"
            f"{OPINION_INSTRUCTION}\nReturn the JSON.",
        )
    return messages
