"""Deterministic stand-in for MedGemma: tests and the local dev server. No network, no randomness."""

from __future__ import annotations

import json
import re
from typing import Any

from datagen.classinfo import CARE_ACTIONS_EN, LABEL_KEYS

_NEG = r"(?:नहीं|नही|नइ|\bnahi\b|\bnahin\b|\bnhi\b|\bnot\b|\bno\b|\bna\b)"

# label -> sign phrases (Devanagari and romanised stems)
_SIGNS: dict[str, tuple[str, ...]] = {
    "not_feeding": (
        "दूध नहीं पी",
        "दूध नही पी",
        "पी नहीं",
        "खा नहीं",
        "नहीं पी रहा",
        "ठीक से पी",
        "theek se pee",
        "doodh nahi pee",
        "kuch nahi kha",
    ),
    "vomiting_everything": ("उल्टी", "ulti", "ultee", "vomit"),
    "convulsions": ("झटके", "दौरे", "दौरा", "jhatke", "daura", "fits", "convuls"),
    "drowsy": ("सुस्त", "सुस्ती", "बेहोश", "सोता रहता", "sust", "behosh", "drowsy"),
    "noisy_breathing": ("सीटी", "घर घर", "घरघर", "siti", "ghar ghar", "whistl"),
    "blue_lips": ("नीले", "नीला", "neele", "neela", "blue"),
    "fast_breathing": ("साँस तेज़", "सांस तेज", "तेज़ साँस", "saans tez", "tez saans"),
    "difficult_breathing": ("साँस लेने में तकलीफ", "सांस लेने में तकलीफ", "छाती धँस", "chhati andar"),
    "fever": ("बुखार", "bukhar"),
}
_HI_NUM = {"एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8,
           "नौ": 9, "दस": 10, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5, "chhe": 6,
           "saat": 7, "aath": 8, "nau": 9, "das": 10}  # fmt: skip


def _cough_days(text: str) -> int | None:
    if not re.search(r"खाँसी|खांसी|खासी|khansi|khaansi|cough", text, re.IGNORECASE):
        return None
    m = re.search(r"(\d+)\s*(?:दिन|din|days?|हफ्ते|hafte|week)", text, re.IGNORECASE)
    if m:
        n = int(m.group(1))
        return n * 7 if re.search(r"हफ्ते|hafte|week", m.group(0), re.IGNORECASE) else n
    for word, n in _HI_NUM.items():
        if re.search(rf"(?<!\w){word}(?!\w)\s*(?:दिन|din)", text, re.IGNORECASE):
            return n
    return None


def extract_labels(text: str) -> dict[str, Any]:
    """The 10 extraction keys: True if the text mentions the sign, False if it negates it, else None."""
    out: dict[str, Any] = {k: None for k in LABEL_KEYS}
    low = text.lower()
    for label, stems in _SIGNS.items():
        for clause in re.split(r"[।.,;?!\n]| और | aur | lekin | par ", low):
            if any(s in clause for s in stems):
                negated = re.search(_NEG, clause) is not None and label != "not_feeding"
                if label == "not_feeding":
                    negated = bool(re.search(r"ठीक से|theek se|पी रहा है|पी रही है", clause))
                out[label] = not negated
                break
    out["cough_days"] = _cough_days(text)
    return out


def _fake_english(cls: str) -> list[str]:
    """Bilingual fixtures for the local test client only."""
    if cls in {"REFER_URGENT", "REFER_NOW"}:
        facility = "a hospital with intensive care" if cls == "REFER_URGENT" else "the hospital"
        return [
            "Your child needs urgent care.",
            f"Take your child to {facility} now.",
            "Leave immediately and carry this slip.",
            "Keep your child warm and upright on the way.",
        ]
    if cls == "REFER_EVAL":
        return [
            "Your child has been coughing for a long time.",
            "Please visit the primary health centre for a check-up.",
            "Take your child for a check-up in the next few days.",
            "If breathing gets harder, go to the hospital immediately.",
        ]
    return [
        "Your child needs treatment and follow-up." if cls == "TREAT" else "You can care for your child at home.",
        "Follow the nurse's instructions.",
        "Come back for a check-up as advised.",
        "If breathing gets harder, go to the hospital immediately.",
    ]


def _slip(facts: dict[str, Any]) -> dict[str, Any]:
    from saans.agents import slip_templates as t  # local import: llm must not depend on agents at import time

    cls = facts["rules"]["class"]
    f = facts["findings"]
    fired = facts["rules"]["fired_rules"]
    family = t.family_lines(cls, None, [])  # no Hindi reasons in the facts block
    care = t.care_lines(cls, int(f["age_months"])) if cls in CARE_ACTIONS_EN else []
    return {
        "nurse_explanation": t.nurse_explanation(cls, [h["reason_en"] for h in fired]),
        "mo_note": t.mo_note(
            cls,
            f,
            [h["reason_en"] for h in fired],
            facts.get("history", []),
            facts["rules"]["discuss_with_mo"],
            None,
        ),
        "family_hi": family,
        "family_en": _fake_english(cls),
        "care_hi": care,
    }


class FakeModelClient:
    model_id = "fake-medgemma"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def generate(
        self, system: str, messages: list[dict[str, str]], max_tokens: int, temperature: float = 0.0
    ) -> str:
        self.calls.append({"system": system, "messages": messages})
        user = messages[-1]["content"] if messages else ""
        if "referral slip" in system:
            m = re.search(r"<facts>\n(.*)\n</facts>", user, re.DOTALL)
            return json.dumps(_slip(json.loads(m.group(1))), ensure_ascii=False)
        if "extract danger signs" in system:
            m = re.search(r"Mother's complaint:\n(.*)\n\nReturn the JSON\.", user, re.DOTALL)
            return json.dumps(extract_labels(m.group(1) if m else user), ensure_ascii=False)
        return "{}"
