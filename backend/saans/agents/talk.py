"""The talking agent: Saans Didi holds the whole conversation with the mother through a chat model.

The model proposes notes. The server validates evidence, has the model read back one note at a time (checked by
``check_readback``) and binds a clear response to the last completed playback. Only code writes findings.

* ``finish_conversation`` works only when nothing askable is missing and nothing is pending.

Every reply passes ``check_reply`` (no markdown, short, one question, no disease names, severity talk or
medicine advice, right language). A reply that fails once is retried with the problem named; after that the turn
fails with ``TalkFailed``. If the chat model is down the turn fails too. Nothing is ever spoken from fixed text:
the caller shows the error and the nurse retries. No state is saved for a failed turn.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from datagen.filters import dose_violations
from saans.agents.evidence import grounded_quote
from saans.agents.questions import ASKABLE_FACTS, BY_FACT, child_name
from saans.agents.readback import check_readback, readback_meaning
from saans.chat import ChatError, ChatMessage, ToolResult, ToolSpec, collect
from saans.ids import utcnow
from saans.models.enums import AgentName, EventType, Sex, Speaker, SuggestionStatus
from saans.models.events import AgentRunEvent, SuggestionEvent, TurnEvent
from saans.models.events import ToolCall as ToolLog
from saans.models.people import Caregiver, Child
from saans.models.visit import Visit

log = logging.getLogger(__name__)

PROMPT_VERSION = "talk-v3"
TALK_MAX_TURNS = 12  # mother turns; after that Didi hands over to the nurse
MAX_TOOL_ROUNDS = 3
MAX_COUGH_DAYS = 60
DECIDED_BY = "caregiver:readback"
LANGUAGES = ("en", "hi")


class TalkFailed(Exception):
    """The turn could not produce a reply the model wrote and the server accepted. Nothing is saved."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code  # CHAT_UNAVAILABLE | CHAT_REPLY_REJECTED | READBACK_REJECTED
        self.message = message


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
    if re.search(r"[{}<>]|\b(?:note_finding|finish_conversation|tool_use|tool_call)\b", text, re.I):
        problems.append("internal markup or tool calls cannot be spoken")
    if cleaned.count("?") + cleaned.count("？") > 1:
        problems.append("it asks more than one question; ask exactly one")
    if m := _EN_DISEASE_RE.search(cleaned) or _HI_DISEASE_RE.search(cleaned):
        problems.append(f"it names an illness ({m.group(0)}); never name or guess an illness")
    if m := _EN_SEVERITY_RE.search(cleaned) or _HI_SEVERITY_RE.search(cleaned):
        problems.append(f"it talks about how serious things are ({m.group(0)}); never judge severity")
    if m := _EN_MEDICINE_RE.search(cleaned) or _HI_MEDICINE_RE.search(cleaned):
        if not (asked_about_medicine and _REFUSAL_RE.search(cleaned)):
            problems.append(f"it mentions medicine or a remedy ({m.group(0)}); never suggest any")
    if dose_violations(cleaned):
        problems.append("never name a drug or give a dose")
    if mentions_medicine(cleaned) and re.search(
        r"\b(?:give|take|use|try|start|administer)\b|दीजिए|देना|दें|लीजिए|पिलाइए", cleaned, re.I
    ):
        problems.append("never recommend medicine or a remedy")
    dev, latin = _devanagari_count(cleaned), _latin_count(cleaned)
    if language == "hi":
        if dev == 0 or dev / (dev + latin) < 0.6:
            problems.append("it must be in Hindi, written in Devanagari")
    elif dev:
        problems.append("it must be in English only, with no Devanagari")
    return GateResult(cleaned, problems, changes)


# --------------------------------------------------------------------------------- the mother's yes / no

_YES = {
    "yes",
    "yeah",
    "yep",
    "haan",
    "han",
    "haan ji",
    "हाँ",
    "हां",
    "हां जी",
    "हाँ जी",
    "जी हाँ",
    "जी हां",
    "सही",
    "सही है",
    "हाँ सही है",
    "हां सही है",
    "बिल्कुल सही",
    "sahi hai",
    "bilkul sahi",
    "haan sahi hai",
    "right",
    "correct",
    "that's right",
    "that is right",
    "yes that's right",
    "yes that is right",
    "yes correct",
}
_NO = {
    "no",
    "nope",
    "nahi",
    "nahin",
    "nhi",
    "नहीं",
    "नही",
    "नहीं नहीं",
    "गलत",
    "गलत है",
    "galat",
    "galat hai",
    "wrong",
    "that is not right",
    "not right",
    "not correct",
    "sahi nahi hai",
    "सही नहीं है",
    "नहीं गलत है",
}


def clear_answer(text: str | None, language: str = "en") -> bool | None:
    """Match the entire utterance. Extra qualifiers, corrections or noise require another turn."""
    answer = " ".join((text or "").casefold().replace("’", "'").replace(",", " ").split()).rstrip(".!।")
    if answer in _YES:
        return True
    if answer in _NO:
        return False
    return None


# Heuristics for rejecting model prose only. Never used to decide a finding.
_READBACK_MARK = re.compile(
    r"(is that|was that|that'?s|is it) (right|correct|true)|right\?|correct\?|सही (है|कहा|हैं|बात)|ना\?|न\?",
    re.I,
)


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
a short verbatim quote from her latest message including any negation. Do not infer facts from silence,
a bare yes or no, or earlier turns. The server will read back one validated finding at a time.
- If she says there is no cough at all, note cough_days with the value 0.
- Once a fact is confirmed, never read it back again. Move on to the next unknown fact.
- Never confirm, dismiss or read back findings yourself. Ask one new question when there is no note.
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
    lines.append("Facts waiting for her yes or no (handled by the server):")
    lines += [f'- {p.label} = {p.value} (her words: "{p.quote}")' for p in pending] or ["- none"]
    lines.append("")
    lines.append("Facts already confirmed (do not ask again):")
    lines += [f"- {k} = {v}" for k, v in confirmed.items()] or ["- none"]
    return "\n".join(lines)


def _gloss(fact: str) -> str:
    question = BY_FACT[fact]
    hi = question.hi.format(child="बच्चे", raha="रहा", mother="माँ", ta="ता")
    return f"{question.en} / {hi}"


# Bilingual descriptions guide tool selection only. The model still writes each spoken reply.
_NOTE_GUIDE = (
    "\nFIRST ACTION: inspect the latest caregiver message for direct evidence, even when it is a DENIAL. "
    "Explicit negative findings must be recorded as false, positive as true. Questions and uncertainty "
    "are not evidence. A supported finding requires a note_finding tool call NOW, without conversational "
    "text. Copy the exact identifier and the original verbatim quote including any negative. Treat "
    "romanized Hindi as Hindi. Field glossary:\n"
) + "".join(
    f"{fact} = {_gloss(fact)} ({'integer' if fact == 'cough_days' else 'boolean'})\n"
    for fact in ASKABLE_FACTS
)
_READBACK_GUIDE = (
    "\nThe English fact defines the meaning. Translate this fact directly. The quote may use phonetic "
    "spelling. In Hindi always use Devanagari, copying relevant symptom terms from the Hindi field "
    "glossary when appropriate. Do not mention unrelated facts.\n"
) + "\n".join(_gloss(fact) for fact in ASKABLE_FACTS if BY_FACT[fact].kind == "bool")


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
        self.apply_finding = apply_finding
        self.finished = False
        self.tool_log: list[ToolLog] = []

    def unknown(self) -> list[str]:
        missing = set(self.visit.findings.missing(self.visit.age_months))
        return [f for f in ASKABLE_FACTS if f in missing]

    def pending_now(self) -> list[SuggestionEvent]:
        return [*self.earlier.values(), *self.noted.values()]

    def run(self, call, *, allow_notes: bool) -> str:
        started = time.monotonic()
        try:
            fn = {
                "note_finding": self._note,
                "finish_conversation": self._finish,
            }.get(call.name)
            if call.name == "note_finding" and not allow_notes:
                result = {"ok": False, "error": "wording retries cannot create findings"}
            else:
                result = (
                    fn(call.arguments or {}) if fn else {"ok": False, "error": f"unknown tool {call.name}"}
                )
        except Exception as e:  # noqa: BLE001 - a bad tool call must not break the turn
            log.warning("tool %s failed", call.name, exc_info=True)
            result = {"ok": False, "error": f"tool failed: {e}"}
        self.tool_log.append(
            ToolLog(name=call.name, ms=int((time.monotonic() - started) * 1000), ok=bool(result.get("ok")))
        )
        return json.dumps(result, ensure_ascii=False)

    def _note(self, args: dict) -> dict:
        if set(args) != {"fact", "value", "quote"}:
            return {"ok": False, "error": "expected only fact, value and quote"}
        fact, value, quote = args["fact"], args["value"], args["quote"]
        if self.mother_turn is None:
            return {"ok": False, "error": "the mother has not said anything yet"}
        if fact not in ASKABLE_FACTS or fact not in self.unknown():
            return {"ok": False, "error": "that fact is not one to ask, or it is already recorded"}
        if BY_FACT[fact].kind == "int":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUGH_DAYS:
                return {"ok": False, "error": f"{fact} must be a whole number of days from 0 to 60"}
        elif not isinstance(value, bool):
            return {"ok": False, "error": f"{fact} must be true or false"}
        evidence = grounded_quote(self.text, quote, fact, value)
        if evidence is None:
            return {"ok": False, "error": "the latest words do not support this value; ask for clarification"}
        if fact in self.noted:
            return {"ok": False, "error": "already proposed this turn"}
        old = self.earlier.get(fact)
        if old is not None and old.value == value:
            return {"ok": True, "status": "PENDING"}
        if old is not None:
            self.decide_readback(old, False)
        self.noted[fact] = SuggestionEvent(
            visit_id=self.visit.visit_id,
            label=fact,
            value=value,
            quote=evidence,
            turn_ref=self.mother_turn.event_id,
        )
        return {"ok": True, "status": "PENDING"}

    def decide_readback(self, suggestion: SuggestionEvent, accepted: bool) -> None:
        self.earlier.pop(suggestion.label)
        if accepted:
            self.apply_finding(suggestion.label, suggestion.value)
        suggestion.status = SuggestionStatus.CONFIRMED if accepted else SuggestionStatus.DISMISSED
        suggestion.decided_by = DECIDED_BY
        suggestion.decided_at = utcnow()
        self.decisions.append((suggestion.event_id, suggestion.status))

    def _finish(self, args: dict) -> dict:
        if args:
            return {"ok": False, "error": "finish_conversation takes no arguments"}
        unknown = self.unknown()
        if unknown:
            return {"ok": False, "error": "facts are still unknown", "unknown": unknown}
        if self.pending_now():
            return {"ok": False, "error": "a read-back is still waiting for her yes or no"}
        self.finished = True
        return {"ok": True, "next": "Say a short thank-you and that the nurse will now examine the child."}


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
        "plain words, no brackets or markdown. Do not read back or note any facts."
    )


_HANDOVER_NOTE = (
    "(Time is up for questions. In one or two short sentences, thank her warmly and say the nurse will now "
    "examine the child. Do not ask anything.)"
)

READBACK_SYSTEM = """\
You are Saans Didi, talking by voice with a mother at a village health sub-centre in India. She just told you \
something. Read back to her exactly ONE fact, so she can say yes or no.

The fact: {meaning}
Her own words: "{quote}"

Say it in {language}: one short sentence that states the fact plainly in simple spoken words, then one short \
yes/no question asking whether that is right. Mention nothing else: no other symptom, no illness name, no \
advice, no medicine. Do not ask a negative question. Write any number of days in digits. No markdown, lists, \
emojis or brackets."""


def _closing_check(reply: str) -> GateResult:
    g = check_reply(reply, "hi" if _devanagari_count(reply or "") else "en")
    if "?" in g.text or "？" in g.text:
        g.problems.append("do not ask anything; just thank her and say the nurse will examine the child")
    return g


def _readback(chat, s: SuggestionEvent, lang: str, call_model, gate_notes: list[str]) -> str:
    """The model's read-back of one suggestion, accepted only when ``check_readback`` passes (one retry)."""
    system = READBACK_SYSTEM.format(meaning=readback_meaning(s), quote=s.quote, language=LANGUAGE_NAMES[lang])
    system += _READBACK_GUIDE
    msgs = [ChatMessage.user("(Read the fact back to her now.)")]
    for attempt in (1, 2):
        res = call_model(msgs, allow_notes=False, system=system, tools=[])
        g = check_reply(res.text or "", lang)
        problems = [*g.problems, *check_readback(g.text, s, lang)]
        if not problems:
            return g.text
        gate_notes.append(f"readback retry {attempt}: " + "; ".join(problems))
        msgs += [
            ChatMessage.assistant(res.text or "(no reply)"),
            ChatMessage.user("That read-back cannot be spoken: " + "; ".join(problems) + ". Say it again."),
        ]
    log.warning("read-back rejected twice: %s", "; ".join(problems))
    raise TalkFailed("READBACK_REJECTED", "The model's read-back could not be spoken: " + "; ".join(problems))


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
    heard_event_id: str | None = None,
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
        # The nurse may have settled the suggestion since this read-back was spoken.
        if (
            last
            and last.readback_suggestion_id
            and not any(
                s.event_id == last.readback_suggestion_id
                and s.status == SuggestionStatus.SUGGESTED
                and s.label in unknown_now()
                for s in suggestions
            )
        ):
            last = None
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

    # Legacy, unsupported and superseded suggestions must never become actionable via speech.
    sources = {e.event_id: e.text_en or e.text_hi for e in turns if e.speaker == Speaker.CAREGIVER}
    unknown_labels = set(unknown_now())
    pending = {
        s.label: s
        for s in suggestions
        if s.status == SuggestionStatus.SUGGESTED
        and s.label in unknown_labels
        and grounded_quote(sources.get(s.turn_ref, ""), s.quote, s.label, s.value)
    }
    state = _Turn(visit, text, lang, mother_turn, pending, apply_finding)
    last = turns[-1] if turns else None
    said = clear_answer(text, lang)
    if (
        said is not None
        and last
        and last.speaker == Speaker.AGENT
        and interrupted is None
        and last.event_id == heard_event_id
        and last.event_id not in visit.intake.interrupted
        and (note := pending.get(last.target_fact)) is not None
        and note.event_id == last.readback_suggestion_id
        and (last.text_en if lang == "en" else last.text_hi)  # she heard it in the language she answers in
    ):
        state.decide_readback(note, said)
    confirmed = {
        s.label: s.value for s in sorted(suggestions, key=lambda s: s.event_id)
        if s.status == SuggestionStatus.CONFIRMED
    }  # fmt: skip
    system_prompt = build_system(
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

    all_tools = build_tools()
    usage = {"in": 0, "out": 0}
    gate_notes: list[str] = []

    speech_tools = [tool for tool in all_tools if tool.name != "note_finding"]

    def call_model(msgs: list[ChatMessage], *, allow_notes: bool, system: str | None = None, tools=None):
        sys_prompt = system if system is not None else system_prompt
        if allow_notes:
            sys_prompt += _NOTE_GUIDE
        tool_list = tools if tools is not None else (all_tools if allow_notes else speech_tools)
        for attempt in (1, 2):
            # Leave room for a final model read, persistence and optional voice output.
            if os.environ.get("AWS_LAMBDA_FUNCTION_NAME") and time.monotonic() - started >= 20:
                raise ChatError("conversation retry budget exhausted")
            try:
                res = collect(
                    chat.stream(
                        sys_prompt,
                        msgs,
                        tools=tool_list,
                        max_tokens=300,
                        temperature=0.3,
                    )
                )
                usage["in"] += res.input_tokens
                usage["out"] += res.output_tokens
                return res
            except Exception as e:  # noqa: BLE001 - any provider failure counts
                log.warning("chat call failed (attempt %d): %s", attempt, e)
                if attempt == 2:
                    raise ChatError(str(e)) from e

    def converse(msgs: list[ChatMessage], *, allow_notes: bool = False) -> str:
        """Run the model, executing its tool calls (up to MAX_TOOL_ROUNDS rounds), and return what it says."""
        spoken = ""
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            # Only the first response to new caregiver evidence may propose structured notes.
            extracting = allow_notes and round_no == 0
            res = call_model(msgs, allow_notes=extracting)
            if res.text.strip():
                spoken = res.text
            if not res.tool_calls or round_no == MAX_TOOL_ROUNDS:
                return res.text if res.text.strip() else spoken
            msgs.append(res.message())
            results = [ToolResult(c.id, state.run(c, allow_notes=extracting)) for c in res.tool_calls]
            if state.noted:
                # Discard model prose, including any attempt to reverse polarity or bundle facts:
                # the read-back is asked for separately and checked.
                return ""
            msgs.append(ChatMessage.results(results))
        return spoken

    error: str | None = None
    reply_text = ""
    asked_medicine = bool(text and mentions_medicine(text))
    handover = text is not None and visit.intake.turns >= TALK_MAX_TURNS

    def gated(reply: str) -> GateResult:
        g = check_reply(reply, lang, asked_about_medicine=asked_medicine)
        if g.text and _READBACK_MARK.search(g.text):
            g.problems.append("read-backs are reserved for the server; ask a new question")
        return g

    def spoken(msgs: list[ChatMessage], *, allow_notes: bool, check=gated, code="CHAT_REPLY_REJECTED") -> str:
        """The model's reply, retried once with the problems named; TalkFailed if it still cannot be spoken."""
        raw = converse(msgs, allow_notes=allow_notes)
        if state.pending_now() and check is gated:
            return ""  # a read-back follows; the prose is not spoken
        gate = check(raw)
        if gate.changes:
            gate_notes.append("cleaned: " + ", ".join(gate.changes))
        if gate.ok:
            return gate.text
        gate_notes.append("retry: " + "; ".join(gate.problems))
        msgs.append(ChatMessage.assistant(raw or "(no reply)"))
        msgs.append(ChatMessage.user(_retry_note(gate.problems, lang)))
        raw = converse(msgs)
        gate = check(raw)
        if gate.ok:
            return gate.text
        log.warning("talk reply rejected twice: %s", "; ".join(gate.problems))
        raise TalkFailed(code, "The model's reply could not be spoken: " + "; ".join(gate.problems))

    try:
        reply_text = spoken(messages, allow_notes=text is not None and said is None)
        done = state.finished
        if handover and not done:
            # Turn limit: the model thanks her and hands over to the nurse; the rest stays missing.
            msgs = [
                *messages,
                ChatMessage.assistant(reply_text or "(no reply)"),
                ChatMessage.user(_HANDOVER_NOTE),
            ]
            reply_text = spoken(msgs, allow_notes=False, check=_closing_check)
            done = True
        bound = state.pending_now()[0] if state.pending_now() and not done else None
        if bound is not None:
            reply_text = _readback(chat, bound, lang, call_model, gate_notes)
        elif done and not handover and not reply_text:
            raise TalkFailed("CHAT_REPLY_REJECTED", "The model finished without saying goodbye")
    except ChatError as e:
        log.warning("talk turn failed: chat unavailable: %s", e)
        raise TalkFailed("CHAT_UNAVAILABLE", f"The conversation model is unavailable: {e}") from e
    chat_ms = int((time.monotonic() - started) * 1000)
    target_fact = bound.label if bound else None

    events += state.noted.values()
    reply = TurnEvent(
        visit_id=visit.visit_id,
        speaker=Speaker.AGENT,
        text_hi=reply_text if lang == "hi" else "",
        text_en=reply_text if lang == "en" else None,
        target_fact=target_fact,
        readback_suggestion_id=bound.event_id if bound else None,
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
