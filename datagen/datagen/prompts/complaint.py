"""Prompt for generating a mother's spoken complaint that asserts a given set of labels."""

from __future__ import annotations

import json
import random
from typing import Any

from datagen.classinfo import LABEL_KEYS

COMPLAINT_PROMPT_VERSION = "complaint-v2"

SCRIPTS = ("devanagari_hindi", "romanised_hinglish", "mixed")
REGISTERS = ("rural_simple", "anxious_rambling", "terse")
FLAVOURS = ("standard", "bhojpuri_tinged", "awadhi_tinged", "rajasthani_tinged", "haryanvi_tinged")
ASR_NOISE = ("none", "light", "heavy")
LENGTHS = ("short", "medium", "long")

_SCRIPT_TEXT = {
    "devanagari_hindi": "Write entirely in Devanagari Hindi (no Latin letters).",
    "romanised_hinglish": "Write in romanised Hindi / Hinglish using only Latin letters (no Devanagari).",
    "mixed": "Mix Devanagari Hindi and romanised/English words naturally, as speech-to-text often outputs.",
}
_REGISTER_TEXT = {
    "rural_simple": "Simple village speech, plain words, a little hesitant.",
    "anxious_rambling": "Anxious and rambling; adds worries and repeats herself, but never invents new symptoms.",
    "terse": "Very short, to the point, few words.",
}
_FLAVOUR_TEXT = {
    "standard": "Standard Hindi.",
    "bhojpuri_tinged": "Light Bhojpuri flavour in word choice (e.g. 'ba', 'bani', 'hamar').",
    "awadhi_tinged": "Light Awadhi flavour in word choice (e.g. 'hai', 'rahe', 'mor').",
    "rajasthani_tinged": "Light Rajasthani flavour in word choice (e.g. 'hai', 'ro', 'mharo').",
    "haryanvi_tinged": "Light Haryanvi flavour in word choice (e.g. 'se', 'ke', 'mhara').",
}
_NOISE_TEXT = {
    "none": "Clean text with normal punctuation.",
    "light": "Mimic speech-to-text: no punctuation, lower case, a couple of homophone slips in non-medical words.",
    "heavy": "Mimic poor speech-to-text: no punctuation, several mis-heard or merged words, "
    "but the key symptom words stay recognisable.",
}
_LENGTH_TEXT = {
    "short": "1 to 2 sentences.",
    "medium": "3 to 4 sentences.",
    "long": "5 to 7 sentences.",
}

SYSTEM = (
    "[task:complaint_generation]\n"
    "You write realistic spoken complaints of mothers in rural India describing a coughing child to a "
    "health worker. You output strict JSON only."
)


def sample_style(rng: random.Random) -> dict[str, str]:
    return {
        "script": rng.choice(SCRIPTS),
        "register": rng.choice(REGISTERS),
        "flavour": rng.choice(FLAVOURS),
        "asr_noise": rng.choices(ASR_NOISE, weights=[2, 4, 2])[0],
        "length": rng.choice(LENGTHS),
    }


def age_phrase(age_months: int) -> str:
    if age_months < 1:
        return "a newborn under 1 month old"
    if age_months < 24:
        return f"{age_months} month(s) old"
    return f"{age_months // 12} year(s) {age_months % 12} month(s) old"


def labels_to_assert(labels: dict[str, Any]) -> dict[str, Any]:
    """Only labels the complaint must assert (non-null); absent labels must NOT be mentioned."""
    return {k: labels[k] for k in LABEL_KEYS if labels.get(k) is not None}


_PLAIN = {
    "fast_breathing": "breathing fast",
    "difficult_breathing": "difficulty breathing / chest pulling in",
    "not_feeding": "not feeding or drinking",
    "vomiting_everything": "vomiting everything",
    "convulsions": "fits / jerks",
    "drowsy": "very sleepy / hard to wake",
    "fever": "fever / hot body",
    "noisy_breathing": "noisy / whistling breathing",
    "blue_lips": "blue lips",
}


def checklist(assertions: dict[str, Any]) -> str:
    """One plain line per label, so weaker models do not skip a denial or invent a duration."""
    lines = []
    for k, v in assertions.items():
        if k == "cough_days":
            lines.append(f"- SAY the cough has lasted {v} days")
        elif v is True:
            lines.append(f"- SAY the child HAS this: {_PLAIN[k]}")
        else:
            lines.append(f"- SAY clearly the child does NOT have this: {_PLAIN[k]}")
    if "cough_days" not in assertions:
        lines.append("- do NOT say how many days the cough has lasted")
    return "\n".join(lines)


def build_complaint_prompt(case: dict[str, Any], style: dict[str, str]) -> tuple[str, str]:
    """Return (system, user)."""
    assertions = labels_to_assert(case["labels"])
    topics = case.get("irrelevant_topics") or []
    user = (
        f"The mother is {case['mother_name']}; her child {case['child_name']} is "
        f"{'a boy' if case['sex'] == 'M' else 'a girl'}, {age_phrase(case['findings']['age_months'])}.\n\n"
        "Write what the mother says, in her own voice, first person.\n\n"
        "WHAT SHE ASSERTS (labels_to_assert):\n"
        "- true  = she says this IS happening.\n"
        "- false = she clearly says this is NOT happening (e.g. 'bukhar nahi hai').\n"
        "- cough_days = number of days of cough; she says it in words or digits.\n"
        "- Any label NOT listed must not be mentioned or hinted at at all.\n"
        "Label meanings: fast_breathing = breathing fast/quick; difficult_breathing = struggling to breathe, "
        "chest pulling in; not_feeding = not drinking or feeding; vomiting_everything = vomits everything he takes; "
        "convulsions = fits/jerks; drowsy = very sleepy, hard to wake, limp; fever = hot body; "
        "noisy_breathing = whistling/wheezing/noisy sound when breathing; blue_lips = lips or tongue turned blue.\n"
        f"<labels_to_assert>{json.dumps(assertions, ensure_ascii=False)}</labels_to_assert>\n"
        "CHECKLIST (every line must be covered; nothing else about symptoms):\n"
        f"{checklist(assertions)}\n\n"
        "She may also say these irrelevant things (optional, do not turn them into symptoms): "
        f"{json.dumps(topics, ensure_ascii=False)}\n\n"
        "STYLE:\n"
        f"- Script: {_SCRIPT_TEXT[style['script']]}\n"
        f"- Register: {_REGISTER_TEXT[style['register']]}\n"
        f"- Regional flavour: {_FLAVOUR_TEXT[style['flavour']]}\n"
        f"- Transcription: {_NOISE_TEXT[style['asr_noise']]}\n"
        f"- Length: {_LENGTH_TEXT[style['length']]}\n"
        f"<style>{json.dumps(style)}</style>\n\n"
        "HARD RULES: no clinical jargon (no 'SpO2', 'oxygen saturation', 'chest indrawing', 'tachypnea', "
        "'respiratory rate', 'IMNCI'); never mention numbers measured by instruments; no drug names or doses; "
        "do not add symptoms that are not listed.\n"
        'Output strict JSON only: {"complaint": "..."}'
    )
    return SYSTEM, user
