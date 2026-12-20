"""Vetted care vocabulary and protocol reference strings. Full examples are for test fixtures only.

Family and care lines are fixed Hindi sentences. Care lines are the Hindi of the vetted English care list
(``datagen.classinfo.care_actions``), so nothing outside that list can reach a family. English text is built
from the rules hits.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from datagen.classinfo import (
    CARE_ACTIONS_EN,
    CLASS_LABEL_EN,
    OLDER_CHILD_ACTIONS,
    PROTOCOL_CONDITION_EN,
    SOOTHE_ACTION,
    YOUNG_INFANT_ACTION,
    care_actions,
)
from datagen.util import devanagari_ratio

CARE_HI: dict[str, str] = {
    "Leave now; do not wait until morning; carry this slip": (
        "अभी निकलिए, सुबह का इंतज़ार बिल्कुल नहीं करें और यह पर्ची साथ ले जाइए।"
    ),
    "Keep the child warm: cover the head and feet": "बच्चे का सिर और पैर ढककर उसे गरम रखिए।",
    "Keep breastfeeding or giving sips on the way if the child can swallow; never force feed": (
        "अगर बच्चा निगल सकता है तो रास्ते में दूध या घूँट-घूँट पानी दीजिए, ज़बरदस्ती मत कीजिए।"
    ),
    "Hold the child upright against your chest so breathing is easier": (
        "बच्चे को छाती से लगाकर सीधा पकड़िए ताकि साँस लेना आसान रहे।"
    ),
    "Gently clean a blocked nose with a clean soft cloth": "बंद नाक को साफ़ मुलायम कपड़े से धीरे से पोंछिए।",
    "If the child has a fit, lay the child on the side and put nothing in the mouth": (
        "अगर झटके आएँ तो बच्चे को करवट से लिटाइए और मुँह में कुछ मत डालिए।"
    ),
    "Go to the hospital with intensive care, not the sub-centre": (
        "गहन देखभाल (आईसीयू) वाले अस्पताल जाइए, उप-केंद्र पर नहीं।"
    ),
    "Keep breastfeeding; feed small amounts more often": (
        "दूध पिलाना जारी रखिए और थोड़ा-थोड़ा करके ज़्यादा बार खिलाइए।"
    ),
    "Keep the child warm, but do not over-wrap": "बच्चे को गरम रखिए, पर बहुत ज़्यादा कपड़े मत लपेटिए।",
    "Gently clean a blocked nose with a clean soft cloth before feeds": (
        "दूध पिलाने से पहले बंद नाक को साफ़ मुलायम कपड़े से धीरे से पोंछिए।"
    ),
    "Keep the child away from chulha smoke and bidi or cigarette smoke": (
        "बच्चे को चूल्हे और बीड़ी-सिगरेट के धुएँ से दूर रखिए।"
    ),
    "Come back after 2 days for follow-up, even if the child seems better": (
        "बच्चा ठीक लगे तब भी 2 दिन बाद दोबारा दिखाने आइए।"
    ),
    "Come back if the cough is not better in 5 days": "5 दिन में खाँसी ठीक न हो तो दोबारा आइए।",
    (
        "Come back or go to hospital at once if breathing gets fast or hard, the child cannot feed, has fits, "
        "is very sleepy or the lips turn blue"
    ): "साँस तेज़ या भारी हो, बच्चा दूध न पिए, झटके आएँ या होंठ नीले हों तो तुरंत अस्पताल जाइए।",
    "Go to the PHC in the next few days for a check-up; it is not an emergency": (
        "अगले कुछ दिनों में पीएचसी जाकर जाँच कराइए; यह इमरजेंसी नहीं है।"
    ),
    "Keep feeding the child well": "बच्चे को अच्छे से खिलाते-पिलाते रहिए।",
    "Cover the mouth when coughing and keep the home airy": "खाँसते समय मुँह ढकिए और घर में हवा आने दीजिए।",
    YOUNG_INFANT_ACTION: "बच्चे को माँ की छाती से चिपकाकर (त्वचा से त्वचा) गरम रखिए।",
    OLDER_CHILD_ACTIONS[0]: "गुनगुना पानी या दाल का पानी ज़्यादा पिलाइए।",
    SOOTHE_ACTION: "गुनगुना पानी गले को आराम देता है; शहद सिर्फ़ 1 साल से बड़े बच्चे को दीजिए।",
}

# Every sentence the vetted list can produce must have a Hindi line.
assert {a for acts in CARE_ACTIONS_EN.values() for a in acts} <= set(CARE_HI)

# The lines that matter most when only 4 fit: where to go / when to come back first.
_PRIORITY = (
    "Leave now",
    "intensive care",
    "Come back after 2 days",
    "Come back if the cough",
    "Go to the PHC",
)
_DANGER_RETURN_PREFIX = "Come back or go to hospital"

# Additional permitted wording of follow-up intervals in generated family text.
FOLLOW_UP_VARIANTS_HI = {
    "TREAT": ("2 दिन बाद फॉलो-अप के लिए स्वास्थ्य केंद्र वापस आइए।",),
}

FAMILY_HI: dict[str, list[str]] = {
    "REFER_URGENT": [
        "{who} की हालत बहुत गंभीर है।",
        "{reason}",
        "इसे अभी गहन देखभाल वाले बड़े अस्पताल ले जाना ज़रूरी है।",
        "देर मत कीजिए, अभी निकलिए और यह पर्ची साथ ले जाइए।",
        "रास्ते में बच्चे को गोद में सीधा रखिए और गरम रखिए।",
    ],
    "REFER_NOW": [
        "{who} की साँस की बीमारी गंभीर है।",
        "{reason}",
        "इसे अभी अस्पताल ले जाना ज़रूरी है, घर पर इलाज काफ़ी नहीं है।",
        "देर मत कीजिए, अभी निकलिए और यह पर्ची साथ ले जाइए।",
        "रास्ते में बच्चे को गोद में सीधा रखिए और गरम रखिए।",
    ],
    "TREAT": [
        "{who} को निमोनिया की आशंका है।",
        "{reason}",
        "नर्स दीदी इलाज की पहली खुराक चार्ट के अनुसार देंगी।",
        "बच्चे को घर पर संभालिए और 2 दिन बाद दोबारा दिखाने आइए।",
        "साँस तेज़ हो, बच्चा दूध न पिए या झटके आएँ तो तुरंत अस्पताल जाइए।",
    ],
    "HOME_CARE": [
        "{who} को साधारण खाँसी-ज़ुकाम है, निमोनिया के संकेत नहीं मिले।",
        "{reason}",
        "बच्चे की देखभाल घर पर की जा सकती है।",
        "5 दिन में खाँसी ठीक न हो तो दोबारा दिखाने आइए।",
        "साँस तेज़ हो, बच्चा दूध न पिए या होंठ नीले हों तो तुरंत अस्पताल जाइए।",
    ],
    "REFER_EVAL": [
        "{who} को खाँसी बहुत दिनों से है।",
        "{reason}",
        "इसकी जाँच अस्पताल या पीएचसी में करानी चाहिए, यह इमरजेंसी नहीं है।",
        "अगले कुछ दिनों में बच्चे को जाँच के लिए ले जाइए।",
        "साँस तेज़ हो, बच्चा दूध न पिए या होंठ नीले हों तो तुरंत अस्पताल जाइए।",
    ],
    "OUT_OF_SCOPE": [
        "यह जाँच पाँच साल से छोटे बच्चों के लिए बनी है।",
        "इस बच्चे के लिए नर्स दीदी सामान्य तरीके से जाँच करेंगी।",
        "बच्चे की तबीयत बिगड़े तो तुरंत अस्पताल जाइए।",
        "और सवाल हों तो नर्स दीदी से पूछिए।",
    ],
}


def _who(child_name_hi: str | None) -> str:
    """Child's name when written in Devanagari, else a plain word (keeps the lines mostly Devanagari)."""
    if child_name_hi and devanagari_ratio(child_name_hi) > 0.8:
        return child_name_hi
    return "आपके बच्चे"


def family_lines(
    cls: str, child_name_hi: str | None, reasons_hi: Sequence[str], *, max_words: int = 18
) -> list[str]:
    who = _who(child_name_hi)
    reason = reasons_hi[0].strip() if reasons_hi else ""
    if reason and len(reason.split()) > max_words:
        reason = ""
    out = []
    for line in FAMILY_HI[cls]:
        if "{reason}" in line:
            if not reason:
                continue
            line = reason if reason.endswith(("।", ".")) else reason + "।"
        out.append(line.format(who=who))
    while len(out) < 4:  # keep the 4 to 6 line shape even when there is no reason line
        out.append(FAMILY_HI[cls][-1])
    return out


def care_lines(cls: str, age_months: int, limit: int = 4) -> list[str]:
    """Hindi care lines for the class and age: at most ``limit``, where-to-go and return advice first."""
    acts = care_actions(cls, age_months)
    ordered = sorted(
        acts,
        key=lambda a: (
            0 if any(p in a for p in _PRIORITY) else 1 if a.startswith(_DANGER_RETURN_PREFIX) else 2
        ),
    )
    return [CARE_HI[a] for a in ordered[:limit]]


def nurse_explanation(cls: str, fired_en: Sequence[str]) -> str:
    line1 = f"{CLASS_LABEL_EN[cls]}: {PROTOCOL_CONDITION_EN.get(cls, 'outside the age range of this tool')}."
    why = "; ".join(fired_en[:2]) or "no rule applies"
    return f"{line1}\nWhy: {why}."


def mo_note(
    cls: str,
    findings: dict[str, Any],
    fired_en: Sequence[str],
    history: Sequence[str],
    discuss_with_mo: bool,
    caution_reason: str | None,
    escalations_en: Sequence[str] = (),
) -> str:
    f = findings
    parts = [
        f"{CLASS_LABEL_EN[cls]}. Protocol condition: {PROTOCOL_CONDITION_EN.get(cls, 'out of scope')}.",
        f"Findings: age {f['age_months']} months, weight {f['weight_kg']} kg, temperature {f['temp_c']} C, "
        f"SpO2 {f['spo2']}%, breathing {f['breath_rate']}/min, cough {f['cough_days']} days, "
        f"chest indrawing {'yes' if f['chest_indrawing'] else 'no'}, "
        f"danger signs: {', '.join(f['danger_signs']) or 'none'}, "
        f"red flags: {', '.join(f['red_flags']) or 'none'}"
        + (f", infant signs: {', '.join(f['infant_signs'])}" if f["infant_signs"] else "")
        + ".",
        f"Rules fired: {'; '.join(fired_en)}.",
        f"History: {'; '.join(history) if history else 'no earlier visits recorded'}.",
    ]
    if discuss_with_mo:
        parts.append(f"Discuss with the Medical Officer. {caution_reason or ''}".strip())
    if escalations_en:
        parts.append("Flags for the worker: " + "; ".join(escalations_en) + ".")
    return " ".join(parts)
