"""The talking agent: Saans Didi holds the whole conversation with the mother through a chat model.

The model writes every word Didi says, but it only gathers. Code owns the facts:

* ``note_finding`` creates a PENDING suggestion; it must be read back to the mother.
* ``confirm_finding`` works only on a LATER turn and only when the mother's own words are a clear yes or no.
* ``finish_conversation`` works only when nothing askable is missing and nothing is pending.

Every reply passes ``check_reply`` (no markdown, short, one question, no disease names, severity talk or
medicine advice, right language). A reply that fails once is retried with the problem named; after that the
question bank speaks. If the chat model is down the question bank speaks too, so the visit never stalls.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from saans.agents.intake import bare_yes_no
from saans.agents.questions import (
    ASKABLE_FACTS,
    BY_FACT,
    child_name,
    closing,
    mother_address,
    render,
)
from saans.chat import ChatError, ChatMessage, ToolResult, ToolSpec, collect
from saans.ids import utcnow
from saans.models.enums import AgentName, EventType, Sex, Speaker, SuggestionStatus
from saans.models.events import AgentRunEvent, SuggestionEvent, TurnEvent
from saans.models.events import ToolCall as ToolLog
from saans.models.people import Caregiver, Child
from saans.models.visit import Visit

log = logging.getLogger(__name__)

PROMPT_VERSION = "talk-v1"
TALK_MAX_TURNS = 12  # mother turns; after that Didi hands over to the nurse
MAX_TOOL_ROUNDS = 3
MAX_COUGH_DAYS = 60
DECIDED_BY = "caregiver:readback"
LANGUAGES = ("en", "hi")

# ---------------------------------------------------------------------------------------------- reply gate

_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]|（[^）]*）")
_LIST_MARK = re.compile(r"(?m)^\s*(?:[-*•]+|\d+[.)])\s+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.?!।])\s+")

_EN_DISEASE = r"pneumonia|asthma|bronchitis|bronchiolitis|tuberculosis|\bTB\b|infection|infected|covid|malaria|dengue|typhoid|diagnos\w*"
_HI_DISEASE = (
    "निमोनिया",
    "न्यूमोनिया",
    "अस्थमा",
    "दमा",
    "टीबी",
    "तपेदिक",
    "क्षय रोग",
    "संक्रमण",
    "इन्फेक्शन",
    "इंफेक्शन",
    "ब्रोंकाइटिस",
    "मलेरिया",
    "डेंगू",
    "टाइफाइड",
)
_EN_SEVERITY = (
    r"serious\w*|severe\w*|worr(?:y|ied|ies|ying)|danger\w*|critical\w*|emergency|life[- ]threatening"
    r"|alarming|concern(?:ed|ing)?|scary|frightening"
)
_HI_SEVERITY = (
    "गंभीर",
    "चिंता",
    "फिक्र",
    "खतरनाक",
    "खतरा",
    "ख़तरा",
    "ख़तरनाक",
    "घबरा",
    "जानलेवा",
    "डरावन",
)
_EN_MEDICINE = (
    r"medicine\w*|medication\w*|syrup\w*|tablets?|pills?|capsules?|antibiotics?|doses?|dosage|honey|steam"
    r"|kadha|kaadha|tulsi|ginger|paracetamol|crocin|ointment|inhaler|injection\w*|remed(?:y|ies)|cough syrup"
)
_HI_MEDICINE = (
    "दवा",
    "सिरप",
    "गोली",
    "टैबलेट",
    "कैप्सूल",
    "एंटीबायोटिक",
    "एंटिबायोटिक",
    "शहद",
    "भाप",
    "काढ़ा",
    "काढा",
    "तुलसी",
    "अदरक",
    "नुस्खा",
    "घरेलू उपाय",
    "इंजेक्शन",
    "पैरासिटामोल",
    "खुराक",
)
_EN_DISEASE_RE = re.compile(_EN_DISEASE, re.I)
_EN_SEVERITY_RE = re.compile(rf"\b(?:{_EN_SEVERITY})\b", re.I)
_EN_MEDICINE_RE = re.compile(rf"\b(?:{_EN_MEDICINE})\b", re.I)
# Devanagari has combining marks that \b does not understand, so Hindi words are matched as substrings.
_HI_DISEASE_RE = re.compile("|".join(_HI_DISEASE))
_HI_SEVERITY_RE = re.compile("|".join(_HI_SEVERITY))
_HI_MEDICINE_RE = re.compile("|".join(_HI_MEDICINE))
# A reply may mention medicine only to say the health worker decides.
_REFUSAL_RE = re.compile(
    r"health worker|nurse|doctor|can'?t (?:say|advise|tell)|cannot (?:say|advise|tell)|not able to|decide"
    r"|नर्स|स्वास्थ्य|डॉक्टर|डाक्टर|तय करेंग|बता नहीं|नहीं बता|सलाह नहीं",
    re.I,
)


def _devanagari_count(text: str) -> int:
    return sum(1 for c in text if "ऀ" <= c <= "ॿ" and c not in "।॥")


def _latin_count(text: str) -> int:
    return sum(1 for c in text if c.isascii() and c.isalpha())


def mentions_medicine(text: str) -> bool:
    return bool(_EN_MEDICINE_RE.search(text) or _HI_MEDICINE_RE.search(text))


@dataclass
class GateResult:
    text: str  # cleaned, shortened reply
    problems: list[str] = field(default_factory=list)  # why it cannot be spoken (empty = ok)
    changes: list[str] = field(default_factory=list)  # what was cleaned up

    @property
    def ok(self) -> bool:
        return not self.problems


def _clean(text: str, changes: list[str]) -> str:
    out = text
    out = re.sub(r"\*\*|__|`|#+", "", out)
    out = out.replace("*", "")
    out = _LIST_MARK.sub("", out)
    if out != text:
        changes.append("stripped markdown")
    no_aside = _BRACKETS.sub(" ", out)
    if no_aside != out:
        changes.append("removed bracketed aside")
    flat = re.sub(r"\s+", " ", no_aside).strip()
    if "\n" in text and "stripped markdown" not in changes:
        changes.append("joined lines")
    return flat


def _shorten(text: str, changes: list[str]) -> str:
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
    if len(sentences) <= 2:
        return text
    questions = [s for s in sentences if s.endswith("?")]
    if questions:
        last_q = questions[-1]
        first = sentences[0]
        keep = [last_q] if first == last_q or first.endswith("?") else [first, last_q]
    else:
        keep = sentences[:2]
    changes.append(f"cut {len(sentences)} sentences to {len(keep)}")
    return " ".join(keep)


def check_reply(text: str, language: str, *, asked_about_medicine: bool = False) -> GateResult:
    """Clean a model reply and say whether it may be spoken to the mother.

    ``asked_about_medicine``: the mother's own words were about medicine, so a reply that refuses to advise
    (the health worker decides) may use medicine words. Disease names and severity talk are never allowed.
    """
    changes: list[str] = []
    cleaned = _shorten(_clean(text or "", changes), changes)
    problems: list[str] = []
    if not cleaned:
        return GateResult("", ["the reply is empty"], changes)
    if cleaned.count("?") + cleaned.count("？") > 1:
        problems.append("it asks more than one question; ask exactly one")
    if m := _EN_DISEASE_RE.search(cleaned) or _HI_DISEASE_RE.search(cleaned):
        problems.append(f"it names an illness ({m.group(0)}); never name or guess an illness")
    if m := _EN_SEVERITY_RE.search(cleaned) or _HI_SEVERITY_RE.search(cleaned):
        problems.append(f"it talks about how serious things are ({m.group(0)}); never judge severity")
    if m := _EN_MEDICINE_RE.search(cleaned) or _HI_MEDICINE_RE.search(cleaned):
        if not (asked_about_medicine and _REFUSAL_RE.search(cleaned)):
            problems.append(f"it mentions medicine or a remedy ({m.group(0)}); never suggest any")
    dev, latin = _devanagari_count(cleaned), _latin_count(cleaned)
    if language == "hi":
        if dev == 0 or dev / (dev + latin) < 0.6:
            problems.append("it must be in Hindi, written in Devanagari")
    elif dev:
        problems.append("it must be in English only, with no Devanagari")
    return GateResult(cleaned, problems, changes)


# --------------------------------------------------------------------------------- the mother's yes / no

_TOKEN = re.compile(r"[A-Za-z0-9ऀ-ॣ०-ॿ']+")
_YES_TOKENS = {
    "yes", "yeah", "yep", "yup", "haan", "han", "haa", "हाँ", "हां", "हा", "सही", "sahi",
    "right", "correct", "bilkul", "बिल्कुल", "theek", "ठीक",
}  # fmt: skip
_NO_TOKENS = {"no", "nope", "nahi", "nahin", "nhi", "नहीं", "नही", "galat", "गलत", "wrong", "not"}
_NO_PHRASES = re.compile(
    r"not (?:right|correct)|sahi nahi|सही नहीं|सही नही|theek nahi|ठीक नहीं|ठीक नही|right nahi|correct nahi",
    re.I,
)


def clear_answer(text: str | None, language: str = "en") -> bool | None:
    """True / False when the mother's words are a clear yes / no to a read-back, else None."""
    if not text or not text.strip():
        return None
    bare = bare_yes_no(text)
    if bare is not None:
        return bare
    t = text.lower()
    if _NO_PHRASES.search(t):
        return False
    tokens = _TOKEN.findall(t)
    if not tokens or len(tokens) > 8:
        return None
    yes = any(tok in _YES_TOKENS for tok in tokens)
    no = any(tok in _NO_TOKENS for tok in tokens)
    if yes and not no:
        return True
    if no and not yes:
        return False
    return None


def leading_answer(text: str | None, language: str = "en") -> bool | None:
    """Stricter than ``clear_answer``: her words must START with yes or no ("Yes, that's right", "नहीं").

    Used when code settles a read-back by itself, so "she is also not eating" never counts as a no.
    """
    said = clear_answer(text, language)
    if said is None:
        return None
    tokens = _TOKEN.findall((text or "").lower())
    first = tokens[0] if tokens else ""
    if said and first in _YES_TOKENS:
        return True
    if not said and first in _NO_TOKENS - {"not"}:
        return False
    return bare_yes_no(text or "")


# Words that show which fact a read-back is about (English and Hindi), for settling read-backs in code.
_FACT_WORDS: dict[str, tuple[str, ...]] = {
    "danger_signs.cannot_drink_or_feed": (
        "drink",
        "feed",
        "milk",
        " eat",
        "पी रही",
        "पी रहा",
        "पीती",
        "पीता",
        "पीना",
        "पी पा",
        "दूध",
        "खाना",
        "खा रही",
        "खा रहा",
        "खाती",
        "खाता",
    ),
    "danger_signs.vomits_everything": ("vomit", "throw", "उल्टी", "उलटी"),
    "danger_signs.convulsions": (
        "fit",
        "convuls",
        "seizure",
        "shak",
        "jerk",
        "झटके",
        "झटका",
        "दौरा",
        "दौरे",
        "ऐंठ",
    ),
    "danger_signs.lethargic_or_unconscious": (
        "sleep",
        "wake",
        "drows",
        "unconscious",
        "सुस्त",
        "नींद",
        "जाग",
        "बेहोश",
    ),
    "danger_signs.stridor_when_calm": ("sound", "noise", "whistl", "stridor", "आवाज", "आवाज़", "सीटी"),
    "red_flags.cyanosis": ("blue", "lips", "नील", "होंठ"),
    "red_flags.cold_hands_and_feet": ("cold", "hands", "feet", "ठंड", "हाथ", "पैर"),
    "red_flags.gasping_or_irregular_breathing": ("gasp", "stop", "irregular", "हाँफ", "रुक", "अटक"),
    "infant_signs.reduced_movement": ("move", "moving", "हिल", "हरकत"),
    "infant_signs.abnormal_temperature": ("temperature", "hot", "fever", "बुखार", "गरम", "तापमान"),
}
_NUMBER_WORDS = {
    0: ("zero", "शून्य"),
    1: ("one", "एक"), 2: ("two", "दो"), 3: ("three", "तीन"), 4: ("four", "चार"), 5: ("five", "पाँच", "पांच"),
    6: ("six", "छह"), 7: ("seven", "सात"), 8: ("eight", "आठ"), 9: ("nine", "नौ"), 10: ("ten", "दस"),
    14: ("fourteen", "two weeks", "चौदह", "दो हफ्ते", "दो हफ़्ते"),
}  # fmt: skip
_READBACK_MARK = re.compile(
    r"(is that|was that|that'?s|is it) (right|correct|true)|right\?|correct\?|सही (है|कहा|हैं|बात)|ना\?|न\?",
    re.I,
)


_COUGH_WORDS = ("cough", "खांसी", "खाँसी", "खासी")
_NO_COUGH = re.compile(
    r"\bno cough|not (?:been )?cough|without (?:a )?cough|खांसी नहीं|खाँसी नहीं|कोई खांसी", re.I
)


def _said_days(text: str) -> set[int]:
    """The day counts a read-back mentions ("four days", "4 दिन", "दो हफ्ते"); 0 for "no cough"."""
    found = {int(n) for n in re.findall(r"(?<!\d)(\d{1,2})(?!\d)", text)}
    for n, words in _NUMBER_WORDS.items():
        if any(re.search(rf"(?<![a-zऀ-ॿ]){re.escape(w)}(?![a-zऀ-ॿ])", text) for w in words):
            found.add(n)
    if _NO_COUGH.search(text):
        found.add(0)
    return found


def readback_problems(reply: str | None, pending: dict, confirmed: dict) -> list[str]:
    """What is wrong with a read-back question: reading back something not noted, a wrong number of days,
    or a fact that is already confirmed. Empty when the reply is not a read-back or is fine."""
    if not reply or "?" not in reply or not _READBACK_MARK.search(reply.lower()):
        return []
    question = (reply.rsplit("?", 1)[0].split(".")[-1].split("।")[-1] + "?").lower()
    mentioned_pending = set(read_back_facts(reply, pending))
    problems = []
    if any(w in question for w in _COUGH_WORDS):
        days = _said_days(question)
        if "cough_days" in pending:
            value = pending["cough_days"].value
            if days and value not in days:
                problems.append(f"she said {value} days of cough; read back exactly what she said")
            mentioned_pending.add("cough_days")
        elif "cough_days" in confirmed:
            if not mentioned_pending:
                problems.append(
                    "how long the cough has lasted is already confirmed; do not read it back again"
                )
        else:
            problems.append(
                "you are reading back the cough without noting it: call note_finding for cough_days first "
                "(0 if she says there is no cough), or ask her how many days if she has not said"
            )
    repeats = [
        f for f, words in _FACT_WORDS.items()
        if f in confirmed and f not in pending and any(w in question for w in words)
    ]  # fmt: skip
    if repeats and not mentioned_pending:
        problems.append(
            "that is already confirmed; do not read it back again, ask about the next unknown fact"
        )
    return problems


def read_back_facts(reply: str | None, pending: dict[str, SuggestionEvent]) -> list[str]:
    """The waiting facts that Didi's reply reads back, if the reply ends in a read-back question."""
    if not reply or "?" not in reply:
        return []
    question = reply.rsplit("?", 1)[0].split(".")[-1].split("।")[-1] + "?"
    if not _READBACK_MARK.search(reply.lower()):
        return []
    text = question.lower()
    found = []
    for fact, s in pending.items():
        if fact == "cough_days":
            n = s.value if isinstance(s.value, int) else -1
            about_cough = any(w in text for w in _COUGH_WORDS) or "day" in text or "दिन" in text
            if about_cough and n in _said_days(text):
                found.append(fact)
        elif any(w in text for w in _FACT_WORDS.get(fact, ())):
            found.append(fact)
    return found


# ---------------------------------------------------------------------------------------------- the prompt

LANGUAGE_NAMES = {"en": "English", "hi": "Hindi, written in Devanagari script"}

RULES = """\
You are Saans Didi, a warm, calm helper who talks by voice with a mother at a village health sub-centre in \
India. A nurse will examine the child after you. Your only job is to GATHER what the mother can tell you, \
one thing at a time, like a kind older sister.

Rules you must always follow:
- Speak only {language}. Use plain, simple words, as you would speak aloud. No markdown, lists, emojis or \
brackets.
- Say one or two short sentences. Ask exactly one question at a time.
- React first to what she just said (a few kind words), then ask your next question.
- You only gather. Never diagnose, never name an illness, never say how serious or worrying anything is, \
never suggest any medicine, syrup, home remedy or treatment. If she asks about the illness or about medicine, \
say kindly that the health worker will decide, then carry on with your question.
- Never ask for things the nurse measures (breathing rate, oxygen, temperature, weight, chest movement).
- Start with an open question about what is troubling the child. Then follow what she tells you, and cover \
the facts still unknown below. Do not repeat a question she has already answered.
- When she tells you something that matches an unknown fact, call note_finding IN THAT SAME RESPONSE, with \
her own words as the quote, then repeat what SHE said in your own words and ask if that is right, and wait. \
Never read a fact back without noting it first, and never read back anything she did not say.
- If she says there is no cough at all, note cough_days with the value 0.
- Once a fact is confirmed, never read it back again. Move on to the next unknown fact.
- Only on her NEXT message, if she clearly says yes or no to that read-back, call confirm_finding. Never \
confirm in the same turn you noted it. If her answer is unclear, ask the read-back again.
- Never treat silence or "I don't know" as a no. Leave that fact unknown.
- When no fact is unknown and nothing is waiting for a read-back, call finish_conversation, then say a short \
thank-you and that the nurse will now examine the child.
"""


def _age_text(months: int) -> str:
    if months < 24:
        return f"{months} month{'s' if months != 1 else ''}"
    years, rest = divmod(months, 12)
    return f"{years} years" + (f" {rest} months" if rest else "")


def _fact_line(fact: str) -> str:
    q = BY_FACT[fact]
    kind = "a whole number of days (0 to 60)" if q.kind == "int" else "true or false"
    return f"- {fact}: {q.en} ({kind})"


def history_facts(child: Child) -> list[str]:
    """The child's history as short facts (same wording as the slip's get_history tool)."""
    from saans.agents.assessment import get_history

    return get_history(child)


def build_system(
    visit: Visit,
    child: Child,
    caregiver: Caregiver,
    language: str,
    unknown: list[str],
    pending: list[SuggestionEvent],
    confirmed: dict[str, Any],
    history: list[str],
) -> str:
    name = child.name_hi or child.name if language == "hi" else child.name
    mother = (caregiver.name_hi or caregiver.name) if language == "hi" else caregiver.name
    sex = "girl" if child.sex == Sex.F else "boy"
    lines = [RULES.format(language=LANGUAGE_NAMES[language]), ""]
    lines.append(f"The mother is {mother}. The child is {name}, a {sex} aged {_age_text(visit.age_months)}.")
    lines.append("Child history: " + ("; ".join(history) if history else "no earlier visits recorded") + ".")
    lines.append("")
    lines.append("Facts still unknown (ask about these, in any order that follows the conversation):")
    lines += [_fact_line(f) for f in unknown] or ["- none"]
    lines.append("")
    lines.append("Facts waiting for her yes or no (read back, then confirm_finding on her next message):")
    lines += [f'- {p.label} = {p.value} (her words: "{p.quote}")' for p in pending] or ["- none"]
    lines.append("")
    lines.append("Facts already confirmed (do not ask again):")
    lines += [f"- {k} = {v}" for k, v in confirmed.items()] or ["- none"]
    return "\n".join(lines)


def build_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            "note_finding",
            "Record something the mother just told you about one unknown fact. It stays pending until she "
            "confirms your read-back on a later turn.",
            {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "enum": list(ASKABLE_FACTS)},
                    "value": {
                        "type": ["boolean", "integer"],
                        "description": "true/false for signs; a whole number of days for cough_days",
                    },
                    "quote": {"type": "string", "description": "Her own words that support it"},
                },
                "required": ["fact", "value", "quote"],
            },
        ),
        ToolSpec(
            "confirm_finding",
            "Settle a pending fact after the mother clearly said yes or no to your read-back. Only on a "
            "later turn than the note.",
            {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "enum": list(ASKABLE_FACTS)},
                    "confirmed": {"type": "boolean", "description": "true if she said yes, false if no"},
                },
                "required": ["fact", "confirmed"],
            },
        ),
        ToolSpec(
            "finish_conversation",
            "End the conversation once every fact is known and nothing is waiting for a read-back.",
            {"type": "object", "properties": {}},
        ),
    ]


# ---------------------------------------------------------------------------------------- chat history


def _cut(text: str, played: int | None) -> str:
    if played is None or played >= len(text):
        return text
    return text[: max(played, 0)].rstrip() + "…"


def build_history(events: list, language: str, interrupted: dict[str, int]) -> list[ChatMessage]:
    """Chat history from TURN events only (text, no tool calls). A Didi turn she talked over is cut where
    playback stopped. Starts with a user message and alternates roles, as every provider requires."""
    out: list[ChatMessage] = []
    for e in sorted((e for e in events if e.type == EventType.TURN), key=lambda e: e.event_id):
        if e.speaker == Speaker.WORKER:
            continue
        first, second = (e.text_hi, e.text_en) if language == "hi" else (e.text_en, e.text_hi)
        text = (first or second or "").strip()
        if not text:
            continue
        role = "assistant" if e.speaker == Speaker.AGENT else "user"
        if role == "assistant":
            text = _cut(text, interrupted.get(e.event_id))
        if out and out[-1].role == role:
            out[-1].text = f"{out[-1].text} {text}"
        else:
            out.append(ChatMessage(role, text=text))
    if out and out[0].role == "assistant":
        out.insert(0, ChatMessage.user("(The mother has arrived.)"))
    return out


# ------------------------------------------------------------------------------------------ the turn


@dataclass
class TalkResult:
    events: list  # new events to store, in order
    decisions: list[tuple[str, SuggestionStatus]]  # earlier suggestions settled this turn
    reply: TurnEvent | None
    language: str
    done: bool
    error: str | None
    understood: list[dict]
    missing: list[str]
    chat_ms: int = 0
    model_id: str = ""


class _Turn:
    """The state one turn works on, and the tools the model may call."""

    def __init__(
        self,
        visit: Visit,
        text: str | None,
        language: str,
        mother_turn: TurnEvent | None,
        pending: dict[str, SuggestionEvent],
        apply_finding: Callable[[str, Any], None],
    ) -> None:
        self.visit = visit
        self.text = text
        self.language = language
        self.mother_turn = mother_turn
        self.earlier = pending  # PENDING from earlier turns, by fact
        self.noted: dict[str, SuggestionEvent] = {}  # created this turn
        self.decisions: list[tuple[str, SuggestionStatus]] = []
        self.decided = 0
        self.apply_finding = apply_finding
        self.finished = False
        self.tool_log: list[ToolLog] = []

    def unknown(self) -> list[str]:
        missing = set(self.visit.findings.missing(self.visit.age_months))
        return [f for f in ASKABLE_FACTS if f in missing]

    def pending_now(self) -> list[SuggestionEvent]:
        return [*self.earlier.values(), *self.noted.values()]

    def run(self, call) -> str:
        started = time.monotonic()
        try:
            fn = {
                "note_finding": self._note,
                "confirm_finding": self._confirm,
                "finish_conversation": self._finish,
            }.get(call.name)
            result = fn(call.arguments or {}) if fn else {"ok": False, "error": f"unknown tool {call.name}"}
        except Exception as e:  # noqa: BLE001 - a bad tool call must not break the turn
            log.warning("tool %s failed", call.name, exc_info=True)
            result = {"ok": False, "error": f"tool failed: {e}"}
        self.tool_log.append(
            ToolLog(name=call.name, ms=int((time.monotonic() - started) * 1000), ok=bool(result.get("ok")))
        )
        return json.dumps(result, ensure_ascii=False)

    def _note(self, args: dict) -> dict:
        fact, value, quote = args.get("fact"), args.get("value"), args.get("quote")
        if self.mother_turn is None:
            return {"ok": False, "error": "the mother has not said anything yet"}
        if fact not in ASKABLE_FACTS or fact not in self.unknown():
            return {"ok": False, "error": "that fact is not one to ask, or it is already recorded"}
        if BY_FACT[fact].kind == "int":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUGH_DAYS:
                return {"ok": False, "error": f"{fact} must be a whole number of days from 0 to 60"}
        elif not isinstance(value, bool):
            return {"ok": False, "error": f"{fact} must be true or false"}
        if not isinstance(quote, str) or not quote.strip():
            return {"ok": False, "error": "quote must be the mother's own words"}
        old = self.earlier.get(fact)
        if old is not None and old.value == value:
            # Already waiting for her yes/no from an earlier turn: keep that note, so a confirm can follow.
            return {
                "ok": True,
                "status": "PENDING",
                "next": "This was already read back to her earlier. If her words now are a clear yes or no, "
                "call confirm_finding for it.",
            }
        if old is not None:
            self.earlier.pop(fact)
            self.decisions.append((old.event_id, SuggestionStatus.DISMISSED))  # she changed her answer
        self.noted[fact] = SuggestionEvent(
            visit_id=self.visit.visit_id,
            label=fact,
            value=value,
            quote=quote.strip()[:200],
            turn_ref=self.mother_turn.event_id,
        )
        return {
            "ok": True,
            "status": "PENDING",
            "next": "Read it back to her in your reply and wait for her yes or no. Do not call "
            "confirm_finding in this turn.",
        }

    def _confirm(self, args: dict) -> dict:
        fact, confirmed = args.get("fact"), args.get("confirmed")
        if fact in self.noted:
            return {
                "ok": False,
                "error": "you noted this in this turn; read it back and wait for her next message",
            }
        suggestion = self.earlier.get(fact)
        if suggestion is None:
            return {"ok": False, "error": f"nothing is pending for {fact}; call note_finding first"}
        if not isinstance(confirmed, bool):
            return {"ok": False, "error": "confirmed must be true or false"}
        if self.decided:
            return {"ok": False, "error": "settle one read-back per turn; the next one on her next message"}
        said = clear_answer(self.text, self.language)
        if said is None:
            return {"ok": False, "error": "her words are not a clear yes or no; ask the read-back again"}
        if said != confirmed:
            return {"ok": False, "error": f"her words say {'yes' if said else 'no'}, not the opposite"}
        if confirmed:
            self.apply_finding(fact, suggestion.value)
            suggestion.status = SuggestionStatus.CONFIRMED
        else:
            suggestion.status = SuggestionStatus.DISMISSED
        suggestion.decided_by = DECIDED_BY
        suggestion.decided_at = utcnow()
        self.decisions.append((suggestion.event_id, suggestion.status))
        self.earlier.pop(fact)
        self.decided += 1
        return {"ok": True, "status": suggestion.status.value}

    def decide_readback(self, facts: list[str], said: bool) -> list[str]:
        """Settle facts Didi read back in her last reply from the mother's clear yes / no, in code.

        Models do not always call confirm_finding; a clear answer to the read-back must still count.
        """
        done = []
        for fact in facts:
            s = self.earlier.pop(fact, None)
            if s is None:
                continue
            if said:
                self.apply_finding(fact, s.value)
                s.status = SuggestionStatus.CONFIRMED
            else:
                s.status = SuggestionStatus.DISMISSED
            s.decided_by = DECIDED_BY
            s.decided_at = utcnow()
            self.decisions.append((s.event_id, s.status))
            self.decided += 1
            done.append(fact)
        return done

    def _finish(self, args: dict) -> dict:
        unknown = self.unknown()
        if unknown:
            return {"ok": False, "error": "facts are still unknown", "unknown": unknown}
        if self.pending_now():
            return {"ok": False, "error": "a read-back is still waiting for her yes or no"}
        self.finished = True
        return {"ok": True, "next": "Say a short thank-you and that the nurse will now examine the child."}


def _opening(child: Child, caregiver: Caregiver, language: str) -> str:
    if language == "hi":
        return f"नमस्ते {mother_address(caregiver)}, मैं साँस दीदी हूँ। {child_name(child)} को क्या तकलीफ़ है?"
    return f"Hello {caregiver.name}, I am Saans Didi. What is troubling {child.name}?"


def _readback(s: SuggestionEvent, language: str) -> str:
    if language == "hi":
        return f"आपने कहा, {s.quote}। क्या यह सही है?"
    return f'You said, "{s.quote}". Is that right?'


def _generic_question(child: Child, language: str) -> str:
    if language == "hi":
        return f"{child_name(child)} के बारे में और कुछ बताना है?"
    return f"Is there anything else you would like to tell me about {child.name}?"


def _closing_text(caregiver: Caregiver, language: str) -> str:
    hi, en = closing(caregiver)
    return hi if language == "hi" else en


def _understood(suggestions: list[SuggestionEvent]) -> list[dict]:
    latest: dict[str, SuggestionEvent] = {}
    for s in sorted(suggestions, key=lambda s: s.event_id):
        latest[s.label] = s
    status = {"SUGGESTED": "PENDING", "CONFIRMED": "CONFIRMED", "DISMISSED": "DENIED"}
    return [
        {
            "fact": s.label,
            "value": s.value,
            "quote": s.quote,
            "status": status[s.status.value],
            "eventId": s.event_id,
        }
        for s in latest.values()
    ]


def _retry_note(problems: list[str], language: str) -> str:
    return (
        "That reply cannot be spoken: "
        + "; ".join(problems)
        + f". Say it again in {LANGUAGE_NAMES[language]}: one or two short sentences, exactly one question, "
        "plain words, no brackets or markdown. Keep any read-back you were doing."
    )


def run_talk_turn(
    visit: Visit,
    child: Child,
    caregiver: Caregiver,
    history: list,
    text: str | None,
    chat,
    *,
    apply_finding: Callable[[str, Any], None],
    language: str | None = None,
    interrupted: dict | None = None,
) -> TalkResult:
    """One conversation turn. ``history`` is the visit's events so far. Updates ``visit.intake`` in place.

    ``text=None`` starts the conversation (Didi's opening) or, if it has started, returns the current state.
    ``apply_finding(fact, value)`` writes a confirmed finding to the visit (and its edit log).
    """
    started = time.monotonic()
    if language in LANGUAGES:
        visit.intake.language = language
    lang = visit.intake.language
    turns = [e for e in history if e.type == EventType.TURN]
    agent_ids = {e.event_id for e in turns if e.speaker == Speaker.AGENT}
    if interrupted and interrupted.get("eventId") in agent_ids:
        visit.intake.interrupted[interrupted["eventId"]] = max(int(interrupted.get("playedChars", 0)), 0)

    suggestions = [e for e in history if e.type == EventType.SUGGESTION]
    text = text.strip() if text else None

    def unknown_now() -> list[str]:
        missing = set(visit.findings.missing(visit.age_months))
        return [f for f in ASKABLE_FACTS if f in missing]

    if text is None and turns:  # already started: nothing to say again, just the current state
        last = next((e for e in reversed(turns) if e.speaker == Speaker.AGENT), None)
        return TalkResult(
            [], [], last, lang, visit.intake.done, None, _understood(suggestions), unknown_now(), 0, ""
        )

    mother_turn: TurnEvent | None = None
    events: list = []
    if text is not None:
        mother_turn = TurnEvent(
            visit_id=visit.visit_id,
            speaker=Speaker.CAREGIVER,
            text_hi=text if lang == "hi" else "",
            text_en=text if lang == "en" else None,
        )
        events.append(mother_turn)
        visit.intake.turns += 1

    pending = {s.label: s for s in suggestions if s.status == SuggestionStatus.SUGGESTED}
    state = _Turn(visit, text, lang, mother_turn, pending, apply_finding)
    # Settle a read-back in code: the waiting facts Didi's last reply read back are confirmed by her clear
    # yes; a clear no dismisses a single one (several: the model sorts out which was wrong).
    if text is not None and turns and turns[-1].speaker == Speaker.AGENT:
        last = turns[-1]
        read_back = read_back_facts(last.text_en if lang == "en" else last.text_hi, pending)
        said = leading_answer(text, lang)
        if read_back and (said is True or (said is False and len(read_back) == 1)):
            state.decide_readback(read_back, said)
    confirmed = {
        s.label: s.value for s in sorted(suggestions, key=lambda s: s.event_id)
        if s.status == SuggestionStatus.CONFIRMED
    }  # fmt: skip
    system = build_system(
        visit,
        child,
        caregiver,
        lang,
        state.unknown(),
        state.pending_now(),
        confirmed,
        history_facts(child),
    )
    messages = build_history(history, lang, visit.intake.interrupted)
    name = child_name(child) if lang == "hi" else child.name
    if text is not None:
        if messages and messages[-1].role == "user":
            messages[-1].text += " " + text
        else:
            messages.append(ChatMessage.user(text))
    else:
        messages.append(ChatMessage.user(f"(The mother has arrived with {name}. Greet her and begin.)"))

    tools = build_tools()
    usage = {"in": 0, "out": 0}
    gate_notes: list[str] = []

    def call_model(msgs: list[ChatMessage]):
        for attempt in (1, 2):
            try:
                res = collect(chat.stream(system, msgs, tools=tools, max_tokens=300, temperature=0.3))
                usage["in"] += res.input_tokens
                usage["out"] += res.output_tokens
                return res
            except Exception as e:  # noqa: BLE001 - any provider failure counts
                log.warning("chat call failed (attempt %d): %s", attempt, e)
                if attempt == 2:
                    raise ChatError(str(e)) from e

    def converse(msgs: list[ChatMessage]) -> str:
        """Run the model, executing its tool calls (up to MAX_TOOL_ROUNDS rounds), and return what it says."""
        spoken = ""
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            res = call_model(msgs)
            if res.text.strip():
                spoken = res.text
            if not res.tool_calls or round_no == MAX_TOOL_ROUNDS:
                return res.text if res.text.strip() else spoken
            msgs.append(res.message())
            msgs.append(ChatMessage.results([ToolResult(c.id, state.run(c)) for c in res.tool_calls]))
        return spoken

    error: str | None = None
    reply_text = ""
    fell_back = False
    asked_medicine = bool(text and mentions_medicine(text))
    try:

        def gated(reply: str) -> GateResult:
            g = check_reply(reply, lang, asked_about_medicine=asked_medicine)
            if g.text:
                pend = {s.label: s for s in state.pending_now()}
                g.problems.extend(readback_problems(g.text, pend, confirmed))
            return g

        raw = converse(messages)
        gate = gated(raw)
        if gate.changes:
            gate_notes.append("cleaned: " + ", ".join(gate.changes))
        if not gate.ok:
            gate_notes.append("retry: " + "; ".join(gate.problems))
            messages.append(ChatMessage.assistant(raw or "(no reply)"))
            messages.append(ChatMessage.user(_retry_note(gate.problems, lang)))
            gate = gated(converse(messages))
            if not gate.ok:
                gate_notes.append("fallback: " + "; ".join(gate.problems))
        if gate.ok:
            reply_text = gate.text
        else:
            fell_back = True
    except ChatError:
        error = "chat_unavailable"
        fell_back = True
    chat_ms = int((time.monotonic() - started) * 1000)

    done = state.finished
    target_fact: str | None = None
    if fell_back:
        if state.finished:
            reply_text = _closing_text(caregiver, lang)
        elif state.noted:
            reply_text = _readback(list(state.noted.values())[-1], lang)
        elif text is None:
            reply_text = _opening(child, caregiver, lang)
        else:
            pend = {s.label for s in state.pending_now()}
            candidates = [f for f in state.unknown() if f not in pend]
            if candidates:
                fresh = [f for f in candidates if f not in visit.intake.asked_facts]
                target_fact = (fresh or candidates)[0]
                hi, en = render(BY_FACT[target_fact], child, caregiver, visit.age_months)
                reply_text = hi if lang == "hi" else en
                visit.intake.asked_facts = [*visit.intake.asked_facts, target_fact]
            elif not pend:
                reply_text, done = _closing_text(caregiver, lang), True
            else:
                reply_text = _generic_question(child, lang)
    if not done and visit.intake.turns >= TALK_MAX_TURNS and text is not None:
        reply_text, done = _closing_text(caregiver, lang), True  # hand over; the rest stays missing

    events += state.noted.values()
    reply = TurnEvent(
        visit_id=visit.visit_id,
        speaker=Speaker.AGENT,
        text_hi=reply_text if lang == "hi" else "",
        text_en=reply_text if lang == "en" else None,
        target_fact=target_fact,
    )
    events.append(reply)
    visit.intake.done = done
    visit.intake.missing_facts = visit.findings.missing(visit.age_months)
    events.append(
        AgentRunEvent(
            visit_id=visit.visit_id,
            agent=AgentName.INTAKE,
            tools=state.tool_log,
            model_id=getattr(chat, "model_id", "chat"),
            prompt_version=PROMPT_VERSION,
            input_tokens=usage["in"],
            output_tokens=usage["out"],
            latency_ms=chat_ms,
            error=error or ("gate: " + " | ".join(gate_notes) if gate_notes else None),
        )
    )
    all_suggestions = [*suggestions, *state.noted.values()]
    return TalkResult(
        events=events,
        decisions=state.decisions,
        reply=reply,
        language=lang,
        done=done,
        error=error,
        understood=_understood(all_suggestions),
        missing=state.unknown(),
        chat_ms=chat_ms,
        model_id=getattr(chat, "model_id", "chat"),
    )
