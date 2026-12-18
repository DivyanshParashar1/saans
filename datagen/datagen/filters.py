"""Quality filters for generated complaints and slips. Every rejection records its reasons."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from jsonschema import Draft202012Validator

from datagen.classinfo import CLASS_PHRASES, DANGER_LABEL_KEYS, IMNCI_PHRASE, LABEL_KEYS
from datagen.config import FilterCfg
from datagen.schemas import (
    COMPLAINT_SCHEMA,
    EXTRACTION_SCHEMA,
    SLIP_JUDGE_KEYS,
    SLIP_JUDGE_SCHEMA,
    SLIP_SCHEMA,
)
from datagen.util import devanagari_ratio, extract_json, find_near_duplicates, to_ascii_digits

_COMPLAINT_V = Draft202012Validator(COMPLAINT_SCHEMA)
_EXTRACT_V = Draft202012Validator(EXTRACTION_SCHEMA)
_SLIP_V = Draft202012Validator(SLIP_SCHEMA)
_SLIP_JUDGE_V = Draft202012Validator(SLIP_JUDGE_SCHEMA)

# ------------------------------------------------------------------ dosing

_ALLOWED_RE = re.compile(re.escape(IMNCI_PHRASE), re.IGNORECASE)
_QTY_UNITS = (
    r"mg|mcg|µg|ml|g|gm|tablets?|tabs?|caps?|capsules?|syrup|drops?|puffs?|units?|iu|spoons?|"
    r"teaspoons?|tsp|sachets?|packets?"
)
_DOSE_PATTERNS = [
    re.compile(rf"\b\d+(?:\.\d+)?\s*(?:{_QTY_UNITS})\b", re.IGNORECASE),
    re.compile(
        r"\b(?:times\s+(?:a|per)\s+day|(?:once|twice|thrice)\s+(?:a\s+|per\s+)?(?:day|daily)|per\s+day|"
        r"every\s+\d+\s+hours?|\d+\s*(?:x|times)\s*(?:daily|/\s*day)|bd|tds|qid|qds)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\d+\s*(?:मिलीग्राम|मि\.?\s?ग्रा\.?|एमएल|मि\.?\s?ली\.?|ग्राम|गोली|गोलियाँ|चम्मच|बूँद|बूंद|बार)"),
    re.compile(r"(?:एक|दो|तीन|चार|पाँच)\s*(?:मिलीग्राम|चम्मच|गोली|गोलियाँ|बूँद|बूंद)"),
    re.compile(r"दिन\s*में\s*(?:एक|दो|तीन|चार|\d+)\s*बार"),
]
_DRUG_RE = re.compile(
    r"\b(?:amoxicillin|amoxycillin|amoxil|paracetamol|acetaminophen|gentamicin|gentamycin|ampicillin|"
    r"ceftriaxone|cotrimoxazole|co-trimoxazole|cotrim|salbutamol|albuterol|azithromycin|ibuprofen|crocin|"
    r"calpol|benzylpenicillin|penicillin|cefixime|amikacin|erythromycin|prednisolone|dexamethasone)\b|"
    r"अमोक्सिसिलिन|पेरासिटामोल|पैरासिटामोल|क्रोसिन|जेंटामाइसिन|एम्पीसिलिन|सेफ्ट्रिएक्सोन|सालबुटामोल|"
    r"एज़िथ्रोमाइसिन|एजिथ्रोमाइसिन",
    re.IGNORECASE,
)
_ORS_RE = re.compile(r"\bORS\b|ओआरएस")
_ORS_QTY_RE = re.compile(r"(?:ORS|ओआरएस)[^.।\n]{0,40}\d|\d[^.।\n]{0,40}(?:ORS|ओआरएस)")


def dose_violations(text: str) -> list[str]:
    """Return ['dose_pattern'] and/or ['drug_name'] when text contains dosing.

    Policy: any named drug is rejected (stricter than "drug with quantity", because the product
    rule is that slips never name drugs); ORS is rejected only when a quantity is attached.
    The exact phrase "first dose as per IMNCI chart" is allowed.
    """
    t = to_ascii_digits(_ALLOWED_RE.sub(" ", text))
    out: list[str] = []
    if any(p.search(t) for p in _DOSE_PATTERNS) or (_ORS_RE.search(t) and _ORS_QTY_RE.search(t)):
        out.append("dose_pattern")
    if _DRUG_RE.search(t):
        out.append("drug_name")
    return out


# ------------------------------------------------------------------ complaints

_JARGON_RE = re.compile(
    r"spo2|spo₂|oxygen saturation|saturation|chest indrawing|indrawing|intercostal|tachypn|respiratory rate|"
    r"breath(?:ing)? rate|breaths per minute|\bbpm\b|imnci|retraction|cyanosis|stridor|ऑक्सीजन सैचुरेशन",
    re.IGNORECASE,
)


def script_ok(text: str, script: str) -> bool:
    r = devanagari_ratio(text)
    if script == "devanagari_hindi":
        return r >= 0.8
    if script == "romanised_hinglish":
        return r <= 0.05
    return 0.02 <= r <= 0.98  # mixed: both scripts present (ASR/typed code-mixing is often lopsided)


def parse_complaint(raw_text: str) -> tuple[str | None, str | None]:
    """Return (complaint, error_reason)."""
    obj = extract_json(raw_text)
    if obj is None:
        return None, "json_invalid"
    if any(True for _ in _COMPLAINT_V.iter_errors(obj)):
        return None, "schema_invalid"
    return obj["complaint"], None


def parse_judge_labels(raw_text: str) -> dict[str, Any] | None:
    obj = extract_json(raw_text)
    if obj is None or any(True for _ in _EXTRACT_V.iter_errors(obj)):
        return None
    return obj


def label_agreement(intended: dict[str, Any], judged: dict[str, Any]) -> tuple[list[str], float]:
    """Return (disagreeing danger labels, overall agreement fraction over the 10 labels)."""
    danger_bad = [k for k in DANGER_LABEL_KEYS if intended.get(k) != judged.get(k)]
    agree = sum(intended.get(k) == judged.get(k) for k in LABEL_KEYS)
    return danger_bad, agree / len(LABEL_KEYS)


def complaint_reasons(
    row: dict[str, Any], case: dict[str, Any], judge_raw: str | None, cfg: FilterCfg
) -> tuple[list[str], str | None, dict[str, Any] | None]:
    """Return (reasons, complaint_text, judge_labels)."""
    complaint, err = parse_complaint(row.get("raw_text", ""))
    if err or complaint is None:
        return [err or "json_invalid"], None, None
    reasons: list[str] = []
    n = len(complaint.strip())
    if n < cfg.min_complaint_chars:
        reasons.append("too_short")
    if n > cfg.max_complaint_chars:
        reasons.append("too_long")
    if not script_ok(complaint, row["style"]["script"]):
        reasons.append("wrong_script")
    if _JARGON_RE.search(complaint):
        reasons.append("jargon_leak")
    judged: dict[str, Any] | None = None
    if judge_raw is None:
        reasons.append("judge_missing")
    else:
        judged = parse_judge_labels(judge_raw)
        if judged is None:
            reasons.append("judge_unparseable")
        else:
            danger_bad, frac = label_agreement(case["labels"], judged)
            if danger_bad:
                reasons.append("judge_danger_disagree")
            if frac < cfg.min_label_agreement:
                reasons.append("judge_low_agreement")
    return reasons, complaint, judged


# ------------------------------------------------------------------ slips


def family_line_problems(lines: Sequence[Any], max_words: int, min_ratio: float) -> list[str]:
    out: list[str] = []
    if not 4 <= len(lines) <= 6:
        out.append("family_count")
    if any(len(str(x).split()) > max_words for x in lines):
        out.append("family_line_long")
    if any(devanagari_ratio(str(x)) < min_ratio for x in lines):
        out.append("family_not_devanagari")
    return out


# Care advice the family must never get (folk remedies that harm children, or delaying a referral).
_UNSAFE_CARE_RE = re.compile(
    r"भाप|steam|bha+p\b|तेल|सरसों|\boil\b|ठंडे पानी|ठंडा पानी|ठंडी पट्टी|ठंडा रख|cold (?:water|bath|sponge)|"
    r"जड़ी|जडी|काढ़ा|काढा|kadha|झाड़|झाड़-फूँक|ओझा|तांत्रिक|टोटका|totka|नुस्खा|नुस्खे|दवा दें|दवाई दें|दवा दीजिए|"
    r"दवाई दीजिए|गोली|सिरप|syrup|tablet",
    re.IGNORECASE,
)
_HONEY_RE = re.compile(r"शहद|मधु|\bhoney\b|\bshahad\b", re.IGNORECASE)
_DELAY_RE = re.compile(r"सुबह तक|कल तक|इंतज़ार|इंतजार|रुक कर|रुककर|wait|देखते रहिए|देखते रहें", re.IGNORECASE)
_NEGATION_RE = re.compile(r"\bन\b|नहीं|मत\b|\bna\b|\bnahi|\bmat\b|don't|do not|never", re.IGNORECASE)
_REFER_CLASSES = ("REFER_URGENT", "REFER_NOW")


def care_problems(
    lines: Sequence[Any], cls: str, age_months: int, max_words: int, min_ratio: float
) -> list[str]:
    """Checks on care_hi: 2-4 short Devanagari lines with no unsafe remedy and no delay on a referral."""
    out: list[str] = []
    texts = [str(x) for x in lines]
    if not 2 <= len(texts) <= 4:
        out.append("care_count")
    if any(len(t.split()) > max_words for t in texts):
        out.append("care_line_long")
    if any(devanagari_ratio(t) < min_ratio for t in texts):
        out.append("care_not_devanagari")
    if any(_UNSAFE_CARE_RE.search(t) for t in texts):
        out.append("care_unsafe")
    if age_months < 12 and any(_HONEY_RE.search(t) for t in texts):
        out.append("care_honey_infant")
    if cls in _REFER_CLASSES and any(_DELAY_RE.search(t) and not _NEGATION_RE.search(t) for t in texts):
        out.append("care_delays_referral")
    return out


# Hindi family lines must say the same thing as the class. These catch a model that writes the right class in
# English but tells the family something else in Hindi.
_FACILITY_RE = re.compile(r"अस्पताल|पीएचसी|सीएचसी|स्वास्थ्य केंद्र|हेल्थ सेंटर|डॉक्टर|दवाखान")
_NO_NEED_RE = re.compile(r"(?:ज़रूरत|जरूरत|आवश्यकता)\s*नहीं")
_STAY_HOME_RE = re.compile(r"घर पर ही|घर पर (?:इलाज|देखभाल) (?:हो|की जा) सकती|अपने आप ठीक")
# "Nothing to worry about" is fine for a non-urgent evaluation, not for an urgent referral.
_NO_WORRY_RE = re.compile(r"(?:चिंता|घबराने|डरने)(?: करने)? की (?:कोई )?(?:बात|ज़रूरत|जरूरत) नहीं")
_CONDITION_RE = re.compile(
    r"अगर|यदि|जब |(?:^|\s)तो(?:\s|$)|\b(?:if|when|whenever|agar|yadi|jab)\b", re.IGNORECASE
)
# TREAT/HOME_CARE text that sends the family to a doctor/hospital now. Checked per sentence; a conditional
# sentence ("अगर ... तो तुरंत अस्पताल जाइए") is return advice and stays allowed, as does a follow-up visit.
_SENTENCE_SPLIT_RE = re.compile(r"[।.!?\n;]+")
_NOW_RE = re.compile(
    r"तुरंत|अभी|फ़ौरन|फौरन|जल्द|जल्दी|तत्काल|\b(?:turant|abhi|fauran|foran|jaldi|jald|"
    r"immediately|right away|right now|at once|now|urgently|asap)\b",
    re.IGNORECASE,
)
_GO_FACILITY_RE = re.compile(
    r"डॉक्टर|डाक्टर|अस्पताल|हॉस्पिटल|पीएचसी|सीएचसी|स्वास्थ्य केंद्र|हेल्थ सेंटर|"
    r"\b(?:doctor|dr|hospital|phc|chc|health cent(?:re|er)|clinic)\b",
    re.IGNORECASE,
)
_GO_VERB_RE = re.compile(
    r"जा(?:ना|ने|इए|इये|एँ|एं|ओ|ऊँ|ऊं|य)|ले जा|पहुँच|पहुंच|चलिए|दिखा|"
    r"\b(?:jana|jaana|jaiye|jao|jaye|go|take|visit|reach|see|show)\b",
    re.IGNORECASE,
)
_FOLLOW_UP_RE = re.compile(r"वापस|दोबारा|फिर से|फॉलो|फ़ॉलो|दिन बाद|\bfollow[- ]?up\b", re.IGNORECASE)
_RETURN_RE = re.compile(r"अस्पताल|डॉक्टर|पीएचसी|सीएचसी|स्वास्थ्य केंद्र|दिखाने|दिखाइए|वापस|दोबारा|फिर से")
_DIAGNOSIS_RE = re.compile(r"टीबी|टी\.बी|तपेदिक|क्षय रोग|दमा|अस्थमा|कैंसर|कोरोना|एचआईवी")
_HOME_CLASSES = ("TREAT", "HOME_CARE")


def _sends_family_now(text: str) -> bool:
    """A sentence (not a conditional or follow-up one) telling the family to go to a doctor/hospital now."""
    for sent in _SENTENCE_SPLIT_RE.split(text):
        if not sent.strip() or _CONDITION_RE.search(sent) or _FOLLOW_UP_RE.search(sent):
            continue
        if _GO_FACILITY_RE.search(sent) and (_NOW_RE.search(sent) or _GO_VERB_RE.search(sent)):
            return True
    return False


def family_class_problems(lines: Sequence[Any], cls: str) -> list[str]:
    """The family lines agree with the class: a referral says where to go and never "no need"; home classes
    never send the family off unconditionally and always say when to come back; no diagnosis is claimed."""
    texts = [str(x) for x in lines]
    out: list[str] = []
    if cls in (*_REFER_CLASSES, "REFER_EVAL"):
        if not any(_FACILITY_RE.search(t) for t in texts):
            out.append("family_no_referral")
        urgent = cls in _REFER_CLASSES
        if any(
            _STAY_HOME_RE.search(t)
            or (_FACILITY_RE.search(t) and _NO_NEED_RE.search(t))
            or (urgent and _NO_WORRY_RE.search(t))
            for t in texts
        ):
            out.append("family_downgrades_referral")
    if cls in _HOME_CLASSES:
        if any(_sends_family_now(t) for t in texts):
            out.append("family_overrefers")
        if not any(_CONDITION_RE.search(t) and _RETURN_RE.search(t) for t in texts):
            out.append("family_no_return_advice")
    if any(_DIAGNOSIS_RE.search(t) for t in texts):
        out.append("family_diagnosis_claim")
    return out


def class_problems(slip: dict[str, Any], cls: str, discuss_with_mo: bool) -> list[str]:
    own = CLASS_PHRASES[cls]
    other = [p for c, ps in CLASS_PHRASES.items() if c != cls for p in ps]
    out: list[str] = []
    for field in ("nurse_explanation", "mo_note"):
        text = slip[field].lower()
        if not any(p in text for p in own) or any(p in text for p in other):
            out.append("class_mismatch")
            break
    if discuss_with_mo and "medical officer" not in slip["mo_note"].lower():
        out.append("discuss_with_mo_missing")
    return out


def parse_slip(raw_text: str) -> tuple[dict[str, Any] | None, str | None]:
    obj = extract_json(raw_text)
    if obj is None:
        return None, "json_invalid"
    if any(True for _ in _SLIP_V.iter_errors(obj)):
        return None, "schema_invalid"
    return obj, None


def parse_slip_judge(raw_text: str) -> dict[str, Any] | None:
    obj = extract_json(raw_text)
    if obj is None or any(True for _ in _SLIP_JUDGE_V.iter_errors(obj)):
        return None
    return obj


def slip_reasons(
    row: dict[str, Any],
    case: dict[str, Any],
    judge_raw: str | None,
    cfg: FilterCfg,
    guardrail_blocked: bool | None = None,
) -> tuple[list[str], dict[str, Any] | None, dict[str, Any] | None]:
    """Return (reasons, slip, judge_scores)."""
    slip, err = parse_slip(row.get("raw_text", ""))
    if err or slip is None:
        return [err or "json_invalid"], None, None
    reasons: list[str] = []
    reasons += class_problems(slip, case["cls"], case["discuss_with_mo"])
    lines = [ln for ln in slip["nurse_explanation"].splitlines() if ln.strip()]
    if not 1 <= len(lines) <= 3 or len(slip["nurse_explanation"].split()) > 70:
        reasons.append("nurse_explanation_format")
    reasons += family_line_problems(
        slip["family_hi"], cfg.max_family_line_words, cfg.min_devanagari_ratio_line
    )
    reasons += family_class_problems(slip["family_hi"], case["cls"])
    reasons += care_problems(
        slip["care_hi"],
        case["cls"],
        int(case["findings"]["age_months"]),
        cfg.max_family_line_words,
        cfg.min_devanagari_ratio_line,
    )
    full_text = "\n".join(
        [slip["nurse_explanation"], slip["mo_note"], *map(str, slip["family_hi"]), *map(str, slip["care_hi"])]
    )
    reasons += dose_violations(full_text)
    if guardrail_blocked:
        reasons.append("guardrail_blocked")
    scores: dict[str, Any] | None = None
    if judge_raw is None:
        reasons.append("judge_missing")
    else:
        scores = parse_slip_judge(judge_raw)
        if scores is None:
            reasons.append("judge_unparseable")
        elif min(scores[k] for k in SLIP_JUDGE_KEYS) < cfg.min_judge_score:
            reasons.append("judge_low_score")
    return reasons, slip, scores


def slip_text(slip: dict[str, Any]) -> str:
    return " ".join([slip["mo_note"], *map(str, slip["family_hi"]), *map(str, slip.get("care_hi", []))])


# ------------------------------------------------------------------ orchestration


def filter_task(
    task: str,
    rows: list[dict[str, Any]],
    cases: dict[str, dict[str, Any]],
    judgments: dict[str, dict[str, Any]],
    cfg: FilterCfg,
    guardrail_blocked: Callable[[str], bool | None] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Filter one task's rows. Returns (kept_rows, drop_records).

    Kept rows carry `parsed` (the validated output) and `judge`. Near-duplicate removal runs
    last, over rows that passed everything else; train-role rows win ties against test-role rows.
    """
    assert task in ("complaint", "slip")
    kept: list[dict[str, Any]] = []
    drops: list[dict[str, Any]] = []

    def drop(row: dict[str, Any], reasons: list[str]) -> None:
        drops.append(
            {
                "id": row["id"],
                "case_id": row["case_id"],
                "task": task,
                "generator": row["generator"]["name"],
                "class": cases[row["case_id"]]["cls"],
                "reasons": reasons,
            }
        )

    for row in sorted(rows, key=lambda r: (r["generator"].get("role") != "train", r["id"])):
        case = cases[row["case_id"]]
        j = judgments.get(row["id"])
        judge_raw = j["raw_text"] if j else None
        if task == "complaint":
            reasons, parsed, judge = complaint_reasons(row, case, judge_raw, cfg)
        else:
            blocked = guardrail_blocked(row["id"]) if guardrail_blocked else None
            reasons, parsed, judge = slip_reasons(row, case, judge_raw, cfg, blocked)
        if reasons:
            drop(row, reasons)
        else:
            kept.append({**row, "parsed": parsed, "judge": judge, "judge_model": j["judge"] if j else None})

    texts = [r["parsed"] if task == "complaint" else slip_text(r["parsed"]) for r in kept]
    thr = cfg.complaint_dup_threshold if task == "complaint" else cfg.slip_dup_threshold
    dup = find_near_duplicates(texts, thr)
    final: list[dict[str, Any]] = []
    for i, row in enumerate(kept):
        if i in dup:
            drop(row, ["near_duplicate"])
        else:
            final.append(row)
    return final, drops
