"""Prompt for generating the T2 slip (nurse explanation, MO note, Hindi family instructions)."""

from __future__ import annotations

from typing import Any

from datagen.classinfo import CLASS_LABEL_EN, IMNCI_PHRASE
from datagen.prompts.inference import FAMILY_GUIDE, render_slip_facts
from rules import Findings, RulesResult

SLIP_PROMPT_VERSION = "slip-v3"

SYSTEM = (
    "[task:slip_generation]\n"
    "You write referral slips for a village health worker (ANM) in India caring for a coughing child aged 0-59 "
    "months. A deterministic rules engine has decided the class. You only write words. Output strict JSON only."
)

_CLASS_GUIDE = {
    "REFER_URGENT": "Go to a facility with intensive care immediately; keep the child warm and upright; do not delay.",
    "REFER_NOW": "Go to the nearest hospital/CHC today, now; first dose as per IMNCI chart before leaving.",
    "TREAT": "Treat at the health centre per chart and come back for follow-up in 2 days; return early if worse.",
    "HOME_CARE": "Care at home: feed and fluids, keep warm, clear the nose; return if danger signs appear.",
    "REFER_EVAL": "Cough is long: go to the PHC/CHC for evaluation (for example TB or asthma); not an emergency.",
}


def build_slip_prompt(
    findings: Findings | dict[str, Any], rules_result: RulesResult, history: list[str]
) -> tuple[str, str]:
    cls = rules_result.cls.value
    facts = render_slip_facts(findings, rules_result, history)
    caution = (
        "The facts say discuss_with_mo is true: the mo_note must say to discuss with the Medical Officer, "
        "and the class remains 'Treat and follow up'.\n"
        if rules_result.discuss_with_mo
        else ""
    )
    user = (
        f"The class is FIXED: {CLASS_LABEL_EN[cls]}. Never change, soften or contradict it, and do not name any "
        "other class.\n"
        f"<facts>\n{facts}\n</facts>\n\n"
        "Write JSON with exactly these keys:\n"
        f'1. "nurse_explanation": 2 short English lines (separate with a newline) for the nurse; line 1 must '
        f'contain the exact words "{CLASS_LABEL_EN[cls]}" and the main reason.\n'
        f'2. "mo_note": English referral/clinical note for the Medical Officer: key findings with values, the exact '
        f'words "{CLASS_LABEL_EN[cls]}", the protocol condition from the facts, the rules that fired, and '
        "relevant history.\n"
        '3. "family_hi": a list of 4 to 6 short, simple Hindi sentences in Devanagari (each at most 20 words, '
        "no English or Latin-script words): what is happening, where to go or what to do, "
        "which danger signs to watch on the way.\n"
        '4. "care_hi": a list of 2 to 4 short, simple Hindi sentences in Devanagari (each at most 20 words): how '
        "to look after the child at home or until reaching the hospital. Pick the most relevant care_options "
        "from the facts and say them simply; add nothing else. No medicine, no home remedy, no steam, no oil, "
        "no cold bath.\n\n"
        f"Guidance for this class: {_CLASS_GUIDE[cls]}\n"
        f"What family_hi must and must not say: {FAMILY_GUIDE[cls]}\n{caution}"
        f"NEVER write any drug name, dose, quantity or frequency. If treatment is relevant write exactly "
        f'"{IMNCI_PHRASE}".\n'
        "Do not invent findings that are not in the facts.\n"
        'Output strict JSON only: {"nurse_explanation": "...", "mo_note": "...", "family_hi": ["...", "..."], '
        '"care_hi": ["...", "..."]}'
    )
    return SYSTEM, user
