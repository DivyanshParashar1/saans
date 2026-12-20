"""Conservative guard on model-proposed notes, before any read-back or worker decision.

Only the current caregiver turn is evidence. A rejected note remains unknown, never negative.
The lexical checks deliberately abstain on unsupported wording; they are not a classifier.
"""

from __future__ import annotations

import re
import unicodedata

# Keep Devanagari combining marks with their words (Python's \w drops these marks).
_WORD = re.compile(r"(?:[^\W_]|[ऀ-ॣ])+")
_BREAK = re.compile(
    r"[!?।॥,;\n]|(?<!\d)\.|\.(?!\d)|(?<!hands)(?<!haath)(?<!हाथ)\s+(?:but|lekin|magar|लेकिन|मगर|and|aur|और|par|परंतु)\s+",
    re.I,
)
_NEGATIVE = re.compile(
    r"(?:^| )(?:no|not|never|without|nahi|nahin|nhi|na|नहीं|नही|ना|न|cannot|unable|cant|"
    r"didnt|doesnt|isnt|hasnt|havent|dont|wasnt|arent|(?:can|didn|doesn|isn|hasn|haven|don|wasn|aren) t)(?: |$)"
)
_UNCERTAIN = re.compile(r"maybe|not sure|don t know|probably|shayad|pata nahi|शायद|पता नहीं|no problem")
_FEED = "danger_signs.cannot_drink_or_feed"
_VOMIT = "danger_signs.vomits_everything"
_COUGH = re.compile(r"cough|kh+a+n?s[iy]|खां?स|खाँस")
_FITS = "danger_signs.convulsions"
_STRIDOR = "danger_signs.stridor_when_calm"
_INFANT_TEMP = "infant_signs.abnormal_temperature"
_EXTREMITIES = "red_flags.cold_hands_and_feet"
_GASP = "red_flags.gasping_or_irregular_breathing"
_BREATH = re.compile(r"breath|sa+a?ns|साँस|सांस|श्वास")
_REST = re.compile(
    r"\b(?:calm|asleep|quiet|at rest|sleeping|shant|shaant|chup|sote)\b|शांत|शान्त|चुप|सोते|सोया|सोई"
)
_OTHER_FITS = re.compile(
    r"laugh|sneez|giggl|crying|rage|anger|shoe|clothes|shirt|dress|\bfits (?:her|him|me|well|perfectly)\b|हँसी|हंसी|रोने|गुस्से|छींक|hansi|rone"
)

# A matching quote about a different symptom must not become a chip for this one.
_CUES = {
    _FEED: r"\b(?:drink\w*|drank|feed\w*|breastfeed\w*|eat\w*|pee|pi|piya|peeta|peeti|kha)\b|(?:^| )(?:पी|पि[यए]|खा(?: |$))",
    _VOMIT: r"vomit|throw\w* up|threw up|\bulti|उल्टी|उलटी",
    _FITS: r"\b(?:fits|(?:a|one|no) fit|seizures?|convulsions?|jhatak\w*|jhatk\w*|daur[ae])\b|झटक|दौर[ाे]",
    "danger_signs.lethargic_or_unconscious": r"unconscious|letharg|drows|very sleepy|hard to wake|\bsust\b|behosh|बेहोश|सुस्त",
    _STRIDOR: r"stridor|whistl|noisy breath|\bse?eti|\bsiti|सीटी",
    "red_flags.cyanosis": r"\b(?:blue|neel[aei]|nil[aei])\b|नील[ेाी]",
    _EXTREMITIES: r"\b(?:cold|thand\w*)\b|ठंड|ठण्ड",
    _GASP: r"gasp|irregular breath|breath(?:ing|s) (?:is |are |was |were )?irregular|stops? breathing|ruk ruk|haan?f|हाँफ|हांफ|रुक रुक",
    "infant_signs.reduced_movement": r"mov\w* less|less movement|kam hil|कम हिल|कम हरकत|हरकत कम",
    _INFANT_TEMP: r"very (?:hot|cold)|bahu?t (?:garam|thand)|बहुत (?:गरम|गर्म|ठंड|ठण्ड)",
}
_EVERY = re.compile(
    r"\b(?:everything|every (?:feed|meal|sip|bite)|all (?:food|feeds|milk|fluids|of it)|anything|sab|har cheez)\b|जो भी|सब"
)
_DAYS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "chaar": 4,
    "chaudah": 14,
    "चौदह": 14,
    "पंद्रह": 15,
}
_DAY = {"day", "days", "din", "दिन", "दिनों"}
_WEEK = {"week", "weeks", "hafte", "hafta", "हफ्ते", "हफ़्ते", "हफ्ता", "हफ़्ता", "सप्ताह"}


_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _key(word: str) -> str:
    return unicodedata.normalize("NFC", word.casefold()).translate(_DIGITS)


_HI_NUM = {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8,
    "नौ": 9, "दस": 10, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5, "chhe": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10,
}  # fmt: skip


def _quantity(word: str) -> int | None:
    if word.isdecimal() and len(word) <= 3:
        return int(word)
    return _DAYS.get(word, _HI_NUM.get(word))


def parse_cough_days(text: str) -> int | None:
    """Read an entire short answer, never an incidental digit inside a word or a decimal."""
    words = _key(text).strip().rstrip("।.!").split()
    if words and words[-1] in {"se", "से"}:
        words.pop()
    if len(words) not in (1, 2) or (len(words) == 2 and words[1] not in _DAY | _WEEK):
        return None
    n = _quantity(words[0])
    if n is None:
        return None
    days = n * (7 if words[-1] in _WEEK else 1)
    return days if days <= 60 else None


def _days(words: list[str]) -> int | None:
    phrase = " ".join(words)
    if _NEGATIVE.search(phrase):
        if _COUGH.search(phrase) and not set(words).intersection(_DAY | _WEEK):
            return 0
        return None
    # For a standalone answer like "teen din se", reject numbers tied to a different symptom.
    if not _COUGH.search(phrase) and len(words) > 2:
        words = [w for w in words if w not in {"for", "since", "se", "से", "है", "hai", "ago"}]
        if len(words) != 2:
            return None
    durations = []
    for i, unit in enumerate(words):
        if not i or unit not in _DAY | _WEEK:
            continue
        n = _quantity(words[i - 1])
        if n is None:
            return None
        if i >= 2 and (_quantity(words[i - 2]) is not None or words[i - 2] in {"or", "या", "to"}):
            return None  # range or ambiguous answer
        durations.append(n * (7 if unit in _WEEK else 1))
    return durations[0] if len(durations) == 1 else None


def _supports(clause: list[str], span: list[str], fact: str, value: bool | int) -> bool:
    context, quote = " ".join(clause), " ".join(span)
    if _UNCERTAIN.search(context):
        return False
    if fact == "cough_days":
        if _NEGATIVE.search(context) and re.search(r"fever|bukhar|बुखार|vomit|उल्टी|झटके|fits", context):
            return False
        return type(value) is int and 0 <= value <= 60 and _days(span) == _days(clause) == value
    if type(value) is not bool or fact not in _CUES or not re.search(_CUES[fact], quote):
        return False
    negated = bool(_NEGATIVE.search(context))
    if negated != bool(_NEGATIVE.search(quote)):
        return False  # The proposed excerpt dropped a negation.
    # Check the whole clause before accepting a cherry-picked span such as "fits".
    # A negator in a multi-symptom clause can refer to a different symptom.
    if negated and (
        re.search(r"fever|bukhar|बुखार", context)
        or _COUGH.search(context)
        or any(other != fact and re.search(pattern, context) for other, pattern in _CUES.items())
    ):
        return False
    if fact == _FITS:
        if _COUGH.search(context) or _OTHER_FITS.search(context):
            return False
        if negated and not re.search(
            r"\b(?:no|without|never|not|t) (?:any |a |have |had |had a |have a )?(?:fits?|seizures?|convulsions?)\b"
            r"|(?:झटक\S*|दौर[ाे]|jhat\S+|daur[ae]|fits) (?:कभी |kabhi |तो |बिल्कुल )?(?:नहीं|नही|न|nahi|nahin|nhi)"
            r"|(?:नहीं|नही|nahi|nahin) (?:आए |आया |aaye |aaya )?(?:झटक|दौर[ाे]|jhat|daur[ae])",
            quote,
        ):
            return False
    if fact == _STRIDOR and re.search(r"not calm|not at rest|शांत नहीं|shaant nahi", context):
        return False
    if fact == _STRIDOR and re.search(r"play|game|toy|sing|song|khel|खेल|खिलौन|गाना", context):
        return False
    if fact == _STRIDOR and not (
        _REST.search(quote)
        and (_BREATH.search(quote) or "stridor" in quote or (negated and re.search(r"सुनाई|hear", quote)))
    ):
        return False
    if fact == _INFANT_TEMP and not re.search(r"body|baby|child|badan|shar[ie]+r|शरीर|बदन|बच्च", quote):
        return False
    if fact == _GASP and re.search(r"ruk ruk|रुक रुक", quote) and not _BREATH.search(quote):
        return False
    if (
        fact == _FEED
        and re.search(r"\bpee\b", quote)
        and not re.search(r"\b(?:doodh|dudh|pani|paani|raha|rahi|pa|paa|nahi|nahin)\b", context)
    ):
        return False  # English "pee" and romanised Hindi "pee" have different meanings.
    if fact == _FEED and re.search(r"difficult|problem|trouble|dikkat|pareshani|दिक्कत|परेशानी", context):
        return False  # Negation can refer to the difficulty rather than to drinking.
    if fact == _VOMIT and value and not _EVERY.search(quote):
        return False
    if fact == _EXTREMITIES and not (
        re.search(r"hands?|haath|हाथ", quote) and re.search(r"feet|foot|pair|पैर", quote)
    ):
        return False
    if fact == "red_flags.cyanosis" and not re.search(r"lips?|tongue|honth|hoth|jeebh|होंठ|होठ|जीभ", quote):
        return False
    return value == (negated if fact == _FEED else not negated)


def grounded_quote(text: str, quote: str, fact: str, value: bool | int) -> str | None:
    """Return the original contiguous evidence span or None. Never use model prose as the quote."""
    if not isinstance(text, str) or not isinstance(quote, str) or not 0 < len(quote.strip()) <= 200:
        return None
    # A question is not evidence. Ask for an explicit statement instead.
    if any(
        re.search(r"[?？]", sentence) and quote.casefold() in sentence.casefold()
        for sentence in re.split(r"[।!\n]|(?<!\d)\.|\.(?!\d)", text)
    ):
        return None
    wanted = [_key(m[0]) for m in _WORD.finditer(quote)]
    if not wanted:
        return None
    clauses = _BREAK.split(text)
    # A leading bare denial can refer to the previous question or to the following sign.
    if (
        len(clauses) > 1
        and _NEGATIVE.fullmatch(_key(clauses[0].strip()))
        and not _NEGATIVE.search(" ".join(wanted))
    ):
        return None
    result = None
    for clause in clauses:
        tokens = list(_WORD.finditer(clause))
        words = [_key(m[0]) for m in tokens]
        # Do not let a model select just one side of conflicting evidence.
        if type(value) is bool and _supports(words, words, fact, not value):
            return None
        if fact == "cough_days" and _days(words) not in (None, value):
            return None
        for i, token in enumerate(tokens):
            if words[i : i + len(wanted)] != wanted:
                continue
            if not _supports(words, wanted, fact, value):
                return None
            result = clause[token.start() : tokens[i + len(wanted) - 1].end()]
    return result if result and len(result) <= 200 else None


def supporting_clause(text: str, fact: str, value: bool | int) -> str | None:
    """Find a complete, grounded clause for a structured intake chip."""
    for clause in _BREAK.split(text):
        words = [_key(m[0]) for m in _WORD.finditer(clause)]
        if _supports(words, words, fact, value):
            return grounded_quote(text, clause, fact, value)
    return None
