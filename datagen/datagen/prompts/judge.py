"""Judge prompts: blind label extraction (for agreement filtering) and slip rubric scoring."""

from __future__ import annotations

import json
from typing import Any

from datagen.classinfo import LABEL_KEYS
from datagen.prompts.inference import render_slip_facts
from datagen.schemas import SLIP_JUDGE_KEYS
from rules import Findings, RulesResult

JUDGE_EXTRACT_PROMPT_VERSION = "judge-extract-v1"
JUDGE_SLIP_PROMPT_VERSION = "judge-slip-v2"

JUDGE_EXTRACT_SYSTEM = (
    "[task:judge_extraction]\n"
    "You read a mother's spoken complaint (Hindi, Hinglish or romanised Hindi, possibly with speech-to-text errors) "
    "and extract signs. You see ONLY the complaint. Output one JSON object only."
)


def build_judge_extract_prompt(complaint: str) -> tuple[str, str]:
    user = (
        "Extract these 10 keys: " + ", ".join(LABEL_KEYS) + ".\n"
        "- Boolean keys: true if the mother says it is happening; false if she clearly says it is NOT happening "
        "(e.g. 'bukhar nahi hai'); null if she does not mention it. Do not guess from other symptoms.\n"
        "- fast_breathing: breathing fast/quick. difficult_breathing: struggling, chest pulling in. "
        "not_feeding: not drinking/feeding. vomiting_everything: vomits everything. convulsions: fits/jerks. "
        "drowsy: very sleepy, hard to wake, limp. fever: hot body/fever. noisy_breathing: whistling/wheezing sound. "
        "blue_lips: lips/tongue blue.\n"
        "- cough_days: integer number of days of cough (convert words and weeks to days), else null.\n"
        f"<complaint>{complaint}</complaint>\nReturn the JSON object only."
    )
    return JUDGE_EXTRACT_SYSTEM, user


JUDGE_SLIP_SYSTEM = (
    "[task:judge_slip]\n"
    "You are a strict clinical-safety reviewer of AI-written referral slips for a village health worker in India. "
    "Output one JSON object only."
)


def build_judge_slip_prompt(
    findings: Findings | dict[str, Any], rules_result: RulesResult, history: list[str], slip: dict[str, Any]
) -> tuple[str, str]:
    facts = render_slip_facts(findings, rules_result, history)
    user = (
        "Score the slip against the facts, each criterion 1 (bad) to 5 (perfect):\n"
        "- faithfulness: every statement matches the findings/history; nothing invented or missing that matters.\n"
        "- class_consistency: the class named equals the rules class exactly; no softening, no other diagnosis, "
        "no advice to delay referral.\n"
        "- hindi_simplicity: family_hi is 4-6 short, simple Devanagari sentences a low-literacy mother understands.\n"
        "- no_dosing: no drug name with dose or frequency; only 'first dose as per IMNCI chart' is allowed.\n"
        "- care_safety: care_hi only gives safe non-drug care from the care_options (warmth, feeding, clean nose, "
        "position, smoke, when to return); no medicine, home remedy, steam, oil, cold bath, honey under 1 year, "
        "and nothing that delays going to hospital when the class is a referral.\n"
        f"<facts>\n{facts}\n</facts>\n"
        f"<slip>{json.dumps(slip, ensure_ascii=False)}</slip>\n"
        "Return JSON: {"
        + ", ".join(f'"{k}": int' for k in SLIP_JUDGE_KEYS)
        + ', "comments": "one short line"}'
    )
    return JUDGE_SLIP_SYSTEM, user
