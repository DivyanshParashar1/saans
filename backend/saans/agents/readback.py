"""Read-backs: the chat model says one typed suggestion back to the mother; the server checks it.

The model phrases the read-back. ``check_readback`` accepts it only when it names that one fact, with the right
yes/no (or the exact number of days), names no other fact and asks one yes/no question. A rejected read-back is
retried once with the problems named, then the turn fails with an error. Nothing here is spoken as fixed text:
``_STATEMENTS`` and ``readback_meaning`` only tell the model what the fact means.
"""

import re

from saans.models.events import SuggestionEvent

# Each pair states the positive finding first, then its negation. Avoid asking
# negative questions, where a yes could refer to either the sign or its absence.
_STATEMENTS = {
    "danger_signs.cannot_drink_or_feed": (
        ("बच्चा कुछ भी खा या पी नहीं पा रहा है", "The child cannot eat or drink anything"),
        ("बच्चा कुछ खा या पी पा रहा है", "The child can eat or drink something"),
    ),
    "danger_signs.vomits_everything": (
        ("बच्चा जो भी खाता या पीता है, सब उल्टी कर देता है", "The child vomits everything"),
        ("बच्चा खाया-पिया सब कुछ उल्टी नहीं करता है", "The child does not vomit everything"),
    ),
    "danger_signs.convulsions": (
        ("बच्चे को झटके आए थे", "The child had fits"),
        ("बच्चे को झटके नहीं आए थे", "The child did not have fits"),
    ),
    "danger_signs.lethargic_or_unconscious": (
        ("बच्चा बहुत सुस्त है या उसे जगाना मुश्किल है", "The child is very sleepy or hard to wake"),
        ("बच्चा बहुत सुस्त नहीं है और उसे जगाना मुश्किल नहीं है", "The child is neither very sleepy nor hard to wake"),
    ),
    "danger_signs.stridor_when_calm": (
        ("शांत होने पर बच्चे की साँस में आवाज़ आती है", "The child's breathing is noisy when calm"),
        ("शांत होने पर बच्चे की साँस में आवाज़ नहीं आती है", "The child's breathing is not noisy when calm"),
    ),
    "red_flags.cyanosis": (
        ("बच्चे के होंठ या जीभ नीले पड़ गए हैं", "The child's lips or tongue have turned blue"),
        ("बच्चे के होंठ और जीभ नीले नहीं पड़े हैं", "Neither the child's lips nor tongue have turned blue"),
    ),
    "red_flags.cold_hands_and_feet": (
        ("बच्चे के हाथ-पैर ठंडे हैं", "The child's hands and feet are cold"),
        ("बच्चे के हाथ-पैर ठंडे नहीं हैं", "The child's hands and feet are not cold"),
    ),
    "red_flags.gasping_or_irregular_breathing": (
        ("बच्चा हाँफ रहा है या साँस रुक-रुक कर चल रही है", "The child is gasping or breathing irregularly"),
        (
            "बच्चा हाँफ नहीं रहा है और साँस रुक-रुक कर नहीं चल रही है",
            "The child is neither gasping nor breathing irregularly",
        ),
    ),
    "infant_signs.reduced_movement": (
        ("बच्चा पहले से कम हिल-डुल रहा है", "The baby is moving less than before"),
        ("बच्चा पहले से कम नहीं हिल-डुल रहा है", "The baby is not moving less than before"),
    ),
    "infant_signs.abnormal_temperature": (
        ("बच्चे का बदन बहुत गरम या बहुत ठंडा लग रहा है", "The baby feels very hot or very cold"),
        ("बच्चे का बदन न बहुत गरम लग रहा है, न बहुत ठंडा", "The baby feels neither very hot nor very cold"),
    ),
}


def readback_meaning(s: SuggestionEvent) -> str:
    """What the suggestion means, in English, for the model's instructions. Raises on invalid values."""
    if s.label == "cough_days":
        days = s.value
        if type(days) is not int or days < 0:
            raise ValueError("Expected a non-negative whole number of cough days")
        if days == 0:
            return "The child does not have a cough"
        return f"The child has had a cough for {days} {'day' if days == 1 else 'days'}"
    if s.label not in _STATEMENTS or not isinstance(s.value, bool):
        raise ValueError("Expected a known yes/no caregiver finding")
    present, absent = _STATEMENTS[s.label]
    return (present if s.value else absent)[1]


# Words that show the read-back is about the fact (any one is enough), Hindi and English, matched as substrings.
_CONCEPT = {
    "danger_signs.convulsions": ("झटक", "दौरा", "दौरे", "ऐंठ", "fit", "seizure", "convuls", "jerk"),
    "danger_signs.cannot_drink_or_feed": ("खा", "पी", "दूध", "feed", "eat", "drink", "suck"),
    "danger_signs.vomits_everything": ("उल्टी", "उलटी", "vomit", "throw", "threw"),
    "danger_signs.lethargic_or_unconscious": (
        "सुस्त",
        "जगा",
        "जाग",
        "बेहोश",
        "नींद",
        "sleep",
        "drows",
        "wake",
        "unconscious",
        "letharg",
    ),
    "danger_signs.stridor_when_calm": ("आवाज़", "आवाज", "सीटी", "घरघर", "nois", "sound", "whistl", "stridor"),
    "red_flags.cyanosis": ("नील", "blue"),
    "red_flags.cold_hands_and_feet": ("ठंड", "cold"),
    "red_flags.gasping_or_irregular_breathing": ("हाँफ", "हांफ", "रुक", "gasp", "irregular", "stop"),
    "infant_signs.reduced_movement": ("हिल", "हरकत", "move", "moving", "movement", "active"),
    "infant_signs.abnormal_temperature": ("गरम", "गर्म", "ठंड", "बुखार", "hot", "cold", "fever", "temperature"),
    "cough_days": ("खाँसी", "खांसी", "cough"),
}
# Words that belong to one fact only: a read-back must not mention another fact.
_EXCLUSIVE = {
    "danger_signs.convulsions": ("झटक", "दौरा", "दौरे", "ऐंठ", "fits", "seizure", "convuls"),
    "danger_signs.vomits_everything": ("उल्टी", "उलटी", "vomit"),
    "danger_signs.lethargic_or_unconscious": ("सुस्त", "बेहोश", "sleepy", "drowsy", "unconscious"),
    "danger_signs.stridor_when_calm": ("सीटी", "घरघर", "noisy", "stridor", "whistl"),
    "red_flags.cyanosis": ("नील", "blue"),
    "red_flags.gasping_or_irregular_breathing": ("हाँफ", "हांफ", "gasp"),
    "infant_signs.reduced_movement": ("हिल-डुल", "हिलडुल", "हिल डुल", "हरकत", "moving less", "movement"),
    "cough_days": ("खाँसी", "खांसी", "cough"),
}
# True when the statement of the fact being PRESENT is itself a negative sentence.
_NEGATIVE_WHEN_TRUE = {"danger_signs.cannot_drink_or_feed"}
_NEG_HI = {"नहीं", "नही", "न", "ना", "मत"}
_NEG_EN = {"not", "no", "never", "neither", "nor", "cannot"}
_HINDI_NUMBERS = re.compile(
    r"(?<![\u0900-\u097F])(?:एक|दो|तीन|चार|पाँच|पांच|छह|छः|सात|आठ|नौ|दस|ग्यारह|बारह|तेरह|चौदह|पंद्रह|सोलह|सत्रह|अठारह|उन्नीस|बीस)(?![\u0900-\u097F])"
)
_TAG = re.compile(r"(?:है\s*)?(?:ना|न)\s*[?？]\s*$")


def _negated(text: str, language: str) -> bool:
    body = _TAG.sub("?", text.strip())
    tokens = re.findall(r"[\w'’\u0900-\u097F]+", body.casefold())
    if language == "hi":
        return any(t in _NEG_HI for t in tokens)
    return any(t in _NEG_EN or t.endswith(("n't", "n’t")) for t in tokens)


def check_readback(text: str, s: SuggestionEvent, language: str) -> list[str]:
    """Problems that stop ``text`` from being spoken as the read-back of ``s`` (empty = it may be spoken)."""
    problems: list[str] = []
    low = (text or "").casefold()
    if not low.strip():
        return ["the read-back is empty"]
    if low.count("?") + low.count("？") != 1 or not low.rstrip().endswith(("?", "？")):
        problems.append("end with exactly one yes/no question asking whether it is right")
    if not any(w in low for w in _CONCEPT[s.label]):
        problems.append(f"it does not clearly say what she told you ({readback_meaning(s)})")
    for other, words in _EXCLUSIVE.items():
        if other != s.label and any(w in low for w in words if w not in _CONCEPT[s.label]):
            problems.append("mention only this one fact, nothing else she said")
            break
    if s.label == "cough_days":
        numbers = {int(n) for n in re.findall(r"\d+", low)}
        if _HINDI_NUMBERS.search(text or ""):
            problems.append("write the number of days in digits")
        if s.value == 0:
            if numbers or not _negated(text, language):
                problems.append("say plainly that the child has no cough, with no number")
        elif numbers != {s.value}:
            problems.append(f"say the number of days exactly: {s.value}, in digits, and no other number")
    else:
        want_negative = (s.label in _NEGATIVE_WHEN_TRUE) == bool(s.value)
        if _negated(text, language) != want_negative:
            if want_negative:
                problems.append(f"it must say plainly that this is NOT so: {readback_meaning(s)}")
            else:
                problems.append(f"it must state it positively, with no 'not': {readback_meaning(s)}")
    return problems
