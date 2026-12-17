"""Question bank for the intake agent: protocol facts the caregiver can answer.

Measurements the worker takes (breath rate, SpO2, temperature, weight, chest indrawing, severe malnutrition)
are never asked of the mother. Order: urgent danger signs first, then red flags, infant signs, cough days.
"""

from __future__ import annotations

from dataclasses import dataclass

from saans.models.enums import Sex
from saans.models.people import Caregiver, Child


@dataclass(frozen=True)
class Question:
    fact: str  # label in Findings.missing(), e.g. "danger_signs.convulsions"
    hi: str  # Hindi (Devanagari) template; fields: {mother} {child} {raha}
    en: str  # English gloss
    hi_infant: str | None = None  # wording for a child under 2 months
    en_infant: str | None = None
    kind: str = "bool"  # "bool" or "int"


# fmt: off
QUESTION_BANK: tuple[Question, ...] = (
    Question(
        "danger_signs.cannot_drink_or_feed",
        "{mother}, क्या {child} पानी, दूध या खाना कुछ भी पी या खा नहीं पा {raha} है?",
        "Is the child unable to drink or eat anything?",
        "{mother}, क्या {child} माँ का दूध पी नहीं पा {raha} है?",
        "Is the baby unable to take breast milk?",
    ),
    Question(
        "danger_signs.vomits_everything",
        "क्या {child} जो भी खिलाते-पिलाते हैं, सब उल्टी कर दे{ta} है?",
        "Does the child vomit everything?",
    ),
    Question(
        "danger_signs.convulsions",
        "क्या {child} को झटके (दौरे) आए हैं?",
        "Has the child had fits or convulsions?",
    ),
    Question(
        "danger_signs.lethargic_or_unconscious",
        "क्या {child} बहुत सुस्त है, या उठाने पर भी नहीं उठ {raha} है?",
        "Is the child very sleepy or hard to wake?",
    ),
    Question(
        "danger_signs.stridor_when_calm",
        "जब {child} शांत सोया हो, तब क्या साँस में सीटी जैसी आवाज़ आती है?",
        "Is there a whistling or noisy sound when the child is calm?",
    ),
    Question(
        "red_flags.cyanosis",
        "क्या {child} के होंठ या जीभ नीले पड़ गए हैं?",
        "Are the lips or tongue blue?",
    ),
    Question(
        "red_flags.cold_hands_and_feet",
        "क्या {child} के हाथ-पैर ठंडे हैं?",
        "Are the hands and feet cold?",
    ),
    Question(
        "red_flags.gasping_or_irregular_breathing",
        "क्या {child} हाँफ {raha} है, या साँस रुक-रुक कर चल रही है?",
        "Is the child gasping or breathing irregularly?",
    ),
    Question(
        "infant_signs.reduced_movement",
        "क्या {child} पहले से कम हिल-डुल {raha} है?",
        "Is the baby moving less than before?",
    ),
    Question(
        "infant_signs.abnormal_temperature",
        "क्या {child} का बदन बहुत गरम या बहुत ठंडा लग रहा है?",
        "Does the baby's body feel very hot or very cold?",
    ),
    Question(
        "cough_days",
        "{child} को खाँसी कितने दिन से है?",
        "For how many days has the child had a cough?",
        kind="int",
    ),
)
# fmt: on

BY_FACT: dict[str, Question] = {q.fact: q for q in QUESTION_BANK}
ASKABLE_FACTS: tuple[str, ...] = tuple(q.fact for q in QUESTION_BANK)

MAX_TURNS = 10


def _name(hi: str | None, en: str) -> str:
    return hi or en


def mother_address(caregiver: Caregiver) -> str:
    return f"{_name(caregiver.name_hi, caregiver.name)} जी"


def child_name(child: Child) -> str:
    return _name(child.name_hi, child.name)


def render(q: Question, child: Child, caregiver: Caregiver, age_months: int) -> tuple[str, str]:
    """(Hindi, English gloss) for this child. Wording follows the child's sex and the infant variant."""
    infant = age_months < 2 and q.hi_infant is not None
    hi = q.hi_infant if infant else q.hi
    en = q.en_infant if infant else q.en
    raha = "रही" if child.sex == Sex.F else "रहा"
    fields = {
        "mother": mother_address(caregiver),
        "child": child_name(child),
        "raha": raha,
        "ta": "ती" if child.sex == Sex.F else "ता",
    }
    text = hi.format(**fields)
    if "{mother}" not in hi:
        text = f"{fields['mother']}, {text}"
    return text, en


def greeting(child: Child, caregiver: Caregiver) -> tuple[str, str]:
    return (
        f"नमस्ते {mother_address(caregiver)}, मैं साँस दीदी हूँ। मैं {child_name(child)} की खाँसी के बारे में "
        "कुछ सवाल पूछूँगी।",
        f"Hello {caregiver.name}. I am Saans Didi. I will ask a few questions about {child.name}'s cough.",
    )


def closing(caregiver: Caregiver) -> tuple[str, str]:
    return (
        f"धन्यवाद {mother_address(caregiver)}। अब नर्स दीदी बच्चे की जाँच करेंगी।",
        "Thank you. The nurse will now examine the child.",
    )
