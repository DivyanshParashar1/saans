"""Intake agent: asks the caregiver the protocol questions she can answer and proposes chips.

It gathers information only. Its extractions are SuggestionEvents (yellow chips) that the health worker
confirms or dismisses; nothing here writes a finding or decides a class. Which question comes next is decided
by code (``Findings.missing`` + the question bank); the model only reads the caregiver's answer.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from datagen.prompts.inference import build_extract_messages
from datagen.util import extract_json
from saans.agents import IntakeResult
from saans.agents.questions import ASKABLE_FACTS, BY_FACT, MAX_TURNS, closing, greeting, render
from saans.llm import ModelClient
from saans.models.enums import EventType, Speaker, SuggestionStatus
from saans.models.events import SuggestionEvent, TurnEvent
from saans.models.people import Caregiver, Child
from saans.models.visit import Visit

log = logging.getLogger(__name__)

# Extraction key (training label) -> protocol fact. Breath rate, indrawing and fever are the worker's
# measurements, so those extraction keys never become chips.
EXTRACT_TO_FACT: dict[str, str] = {
    "cough_days": "cough_days",
    "not_feeding": "danger_signs.cannot_drink_or_feed",
    "vomiting_everything": "danger_signs.vomits_everything",
    "convulsions": "danger_signs.convulsions",
    "drowsy": "danger_signs.lethargic_or_unconscious",
    "noisy_breathing": "danger_signs.stridor_when_calm",
    "blue_lips": "red_flags.cyanosis",
}

# Words used to find the clause of the answer that supports a chip.
_QUOTE_STEMS: dict[str, tuple[str, ...]] = {
    "cough_days": ("खाँसी", "खांसी", "खासी", "दिन", "khansi", "din", "cough", "हफ्ते", "week"),
    "danger_signs.cannot_drink_or_feed": ("पी", "खा", "दूध", "pee", "doodh", "kha"),
    "danger_signs.vomits_everything": ("उल्टी", "ulti", "vomit"),
    "danger_signs.convulsions": ("झटके", "दौरे", "दौरा", "jhatke", "daura", "fit"),
    "danger_signs.lethargic_or_unconscious": ("सुस्त", "बेहोश", "सोता", "sust", "behosh"),
    "danger_signs.stridor_when_calm": ("सीटी", "घर", "siti", "ghar", "आवाज़", "awaaz"),
    "red_flags.cyanosis": ("नीले", "नीला", "neele", "neela", "blue"),
}
_CLAUSE_SPLIT = re.compile(r"[।.,;?!\n]| और | aur ")

_YES = {
    "हाँ",
    "हां",
    "हा",
    "जी",
    "जी हाँ",
    "जी हां",
    "हाँ जी",
    "हां जी",
    "haan",
    "han",
    "ha",
    "haa",
    "ji",
    "haan ji",
    "han ji",
    "ha ji",
    "haanji",
    "ji haan",
    "ji han",
    "yes",
    "y",
}
_NO = {"नहीं", "नही", "ना", "जी नहीं", "जी नही", "नहीं जी", "नही जी", "nahi", "nahin", "nhi", "na", "no", "n"}
_HI_NUM = {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8,
    "नौ": 9, "दस": 10, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5, "chhe": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10,
}  # fmt: skip
_WEEK = r"(हफ्ते|हफ़्ते|सप्ताह|hafte|week)"


def _norm(text: str) -> str:
    return re.sub(r"[\s।.,!?]+", " ", text.lower()).strip()


def bare_yes_no(text: str) -> bool | None:
    """A bare "हाँ"/"नहीं" answer, so it can be tied to the question that was just asked."""
    t = _norm(text)
    if t in _YES:
        return True
    if t in _NO:
        return False
    return None


def parse_cough_days(text: str) -> int | None:
    """Days from a short answer such as "3 दिन", "तीन दिन से", "दो हफ्ते". None if unclear."""
    t = text.lower()
    num: int | None = None
    weeks = False
    if m := re.search(rf"(\d+)\s*{_WEEK}?", t):
        num, weeks = int(m.group(1)), bool(m.group(2))
    else:
        for word, n in _HI_NUM.items():
            if m := re.search(rf"(?<!\w){word}(?!\w)\s*{_WEEK}?", t):
                num, weeks = n, bool(m.group(1))
                break
    if num is None or num > 365:
        return None
    return num * 7 if weeks else num


def quote_for(fact: str, answer: str) -> str:
    """The clause of the answer that best supports the chip, else the whole answer."""
    stems = _QUOTE_STEMS.get(fact, ())
    for clause in _CLAUSE_SPLIT.split(answer):
        c = clause.strip()
        if c and any(s in c.lower() for s in stems):
            return c
    return answer.strip()


# What counts as the caregiver mentioning a sign. A sign is "present" when a clause mentions it without a
# negation, "absent" when the clause mentions it with one. Feeding is special: "doodh nahi pee raha" (not
# drinking) means the danger sign IS present, so it has its own patterns.
_NEG_RE = re.compile(
    r"नहीं|नही|मत\b|(?:^|\s)(?:ना|न)(?:\s|$)|\bnahi\b|\bnahin\b|\bnhi\b|\bna\b|\bno\b|\bnever\b|\bkabhi nahi",
    re.IGNORECASE,
)
_SIGN_RE: dict[str, re.Pattern[str]] = {
    "danger_signs.convulsions": re.compile(r"झटक|दौर[ाे]|अकड़|jhatk|jhatak|daur[ae]|\bfits?\b|akad", re.I),
    "danger_signs.lethargic_or_unconscious": re.compile(r"बेहोश|सुस्त|behosh|\bsust", re.I),
    "danger_signs.stridor_when_calm": re.compile(r"सीटी|\bsiti|\bseeti", re.I),
    "red_flags.cyanosis": re.compile(r"नील[ेाी]|\bneel[ae]|\bnila|\bblue\b", re.I),
    "danger_signs.vomits_everything": re.compile(r"सब (?:कुछ )?उल्ट|sab(?: kuch)? ult|har cheez ult", re.I),
}
_FEED_RE = re.compile(r"पी|पि[यए]|खा|दूध|\bpee|\bpi[yt]|\bkha|doodh|feed", re.I)


def mentions(fact: str, text: str) -> bool | None:
    """True if the caregiver's words say the sign is present, False if they say it is absent, else None."""
    found: bool | None = None
    for clause in _CLAUSE_SPLIT.split(text):
        c = clause.strip()
        if not c:
            continue
        if fact == "danger_signs.cannot_drink_or_feed":
            if not _FEED_RE.search(c):
                continue
            present = bool(_NEG_RE.search(c))  # "doesn't drink" = sign present
        elif (pattern := _SIGN_RE.get(fact)) is not None and pattern.search(c):
            present = not _NEG_RE.search(c)
        else:
            continue
        if present:
            return True  # any clause saying the sign is there wins
        found = False
    return found


def parse_extraction(raw: str) -> dict[str, Any]:
    """The model's JSON, tolerant of code fences and chatter. {} when nothing parses."""
    return extract_json(raw) or {}


def _clean_value(fact: str, value: Any) -> bool | int | None:
    if value is None:
        return None
    if fact == "cough_days":
        if isinstance(value, bool):
            return None
        try:
            n = int(float(value))
        except (TypeError, ValueError):
            return None
        return n if 0 <= n <= 365 else None
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    return None


def _history_facts(history: list) -> tuple[set[str], str | None]:
    """Facts that already have a live chip, and the fact of the agent's last question."""
    suggested: set[str] = set()
    last_target: str | None = None
    for e in history:
        if e.type == EventType.SUGGESTION and e.status != SuggestionStatus.DISMISSED:
            suggested.add(e.label)
        elif e.type == EventType.TURN and e.speaker == Speaker.AGENT and e.target_fact:
            last_target = e.target_fact
    return suggested, last_target


def _recorded(visit: Visit) -> set[str]:
    """Askable facts already in the findings (no chip or question needed)."""
    return set(ASKABLE_FACTS) - set(visit.findings.missing(visit.age_months))


def _suggest(
    visit: Visit, text: str, target: str | None, model: ModelClient, known: set[str]
) -> list[SuggestionEvent]:
    """Chips from the caregiver's words. A model failure or junk output gives no model chips, never an error."""
    values: dict[str, bool | int] = {}
    try:
        messages = build_extract_messages(text)
        raw = model.generate(messages[0]["content"], messages[1:], max_tokens=250, temperature=0.0)
        parsed = parse_extraction(raw)
    except Exception:
        log.warning("intake extraction failed; continuing without model suggestions", exc_info=True)
        parsed = {}
    for key, fact in EXTRACT_TO_FACT.items():
        if fact in known:
            continue
        v = _clean_value(fact, parsed.get(key))
        said = mentions(fact, text) if fact != "cough_days" else None
        if said is True:
            values[fact] = True  # her words name the sign: never let the model turn it into "no" or miss it
        elif v is False and fact != "cough_days" and said is not False:
            continue  # a "no" chip needs her words to say no; otherwise the question stays open
        elif v is not None:
            values[fact] = v
    # A bare yes/no (or a number) only means something next to the question that was asked.
    if target in BY_FACT and target not in values and target not in known:
        if BY_FACT[target].kind == "bool":
            yn = bare_yes_no(text)
            if yn is not None:
                values[target] = yn
        elif (n := parse_cough_days(text)) is not None:
            values[target] = n
    return [
        SuggestionEvent(visit_id=visit.visit_id, label=fact, value=v, quote=quote_for(fact, text))
        for fact, v in values.items()
    ]


def run_intake_turn(
    visit: Visit,
    child: Child,
    caregiver: Caregiver,
    history: list,
    caregiver_text: str | None,
    model: ModelClient,
) -> IntakeResult:
    """One intake turn. ``history`` is the visit's earlier events. Updates ``visit.intake`` in place.

    ``caregiver_text=None`` starts the conversation (greeting + first question).
    """
    events: list[TurnEvent | SuggestionEvent] = []
    suggested, last_target = _history_facts(history)
    if last_target is None and visit.intake.asked_facts:
        last_target = visit.intake.asked_facts[-1]
    known = suggested | _recorded(visit)

    if caregiver_text is not None and caregiver_text.strip():
        said = caregiver_text.strip()
        turn = TurnEvent(visit_id=visit.visit_id, speaker=Speaker.CAREGIVER, text_hi=said)
        events.append(turn)
        chips = _suggest(visit, said, last_target, model, known)
        for c in chips:
            c.turn_ref = turn.event_id
        events += chips
        known |= {c.label for c in chips}
        visit.intake.turns += 1

    missing = set(visit.findings.missing(visit.age_months))
    asked = set(visit.intake.asked_facts) | ({last_target} if last_target else set())
    # A fact that was asked but answered unclearly is not asked again; the worker can ask in person.
    next_fact = next((f for f in ASKABLE_FACTS if f in missing and f not in asked and f not in known), None)

    if next_fact is None or visit.intake.turns >= MAX_TURNS:
        hi, en = closing(caregiver)
        events.append(TurnEvent(visit_id=visit.visit_id, speaker=Speaker.AGENT, text_hi=hi, text_en=en))
        visit.intake.done = True
        visit.intake.missing_facts = sorted(missing)
        return IntakeResult(events=events, question_hi=None, target_fact=None, done=True)

    q_hi, q_en = render(BY_FACT[next_fact], child, caregiver, visit.age_months)
    if caregiver_text is None and not history:
        g_hi, g_en = greeting(child, caregiver)
        q_hi, q_en = f"{g_hi} {q_hi}", f"{g_en} {q_en}"
    events.append(
        TurnEvent(
            visit_id=visit.visit_id, speaker=Speaker.AGENT, text_hi=q_hi, text_en=q_en, target_fact=next_fact
        )
    )
    visit.intake.asked_facts = [*visit.intake.asked_facts, next_fact]
    visit.intake.missing_facts = sorted(missing)
    return IntakeResult(events=events, question_hi=q_hi, target_fact=next_fact, done=False)
