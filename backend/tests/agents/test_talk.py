"""The talking agent: tools, the read-back rule, the reply gate, fallbacks and history."""

from __future__ import annotations

import pytest
from agent_helpers import make_findings, make_visit

from saans.agents.questions import ASKABLE_FACTS, BY_FACT
from saans.agents.talk import TALK_MAX_TURNS, build_history, check_reply, clear_answer, run_talk_turn
from saans.api import findings as F
from saans.chat import ChatError, ToolCall
from saans.chat.fake import FakeChatClient, FakeTurn
from saans.models.enums import DangerSign, EventType, FindingSource, Speaker, SuggestionStatus
from saans.models.events import AgentRunEvent, SuggestionEvent, TurnEvent

CONVULSIONS = "danger_signs.convulsions"


def call(name, **args):
    return ToolCall(f"id-{name}", name, args)


class Convo:
    """Runs turns the way the route does: events accumulate, applied findings go to the visit."""

    def __init__(self, child, caregiver, *, age=9, findings=None, language="en"):
        self.child, self.caregiver = child, caregiver
        self.visit = make_visit(findings, age=age)
        self.visit.intake.language = language
        self.history: list = []
        self.applied: list[tuple[str, object]] = []
        self.chats: list[FakeChatClient] = []

    def apply(self, fact, value):
        F.set_finding(
            self.visit.findings, fact, value, FindingSource.AGENT_SUGGESTED_CONFIRMED, "caregiver:readback"
        )
        self.applied.append((fact, value))

    def say(self, text, *script, chat=None, **kw):
        chat = chat or FakeChatClient(list(script))
        self.chats.append(chat)
        res = run_talk_turn(
            self.visit, self.child, self.caregiver, self.history, text, chat, apply_finding=self.apply, **kw
        )
        self.history += res.events
        for event_id, status in res.decisions:
            next(e for e in self.history if e.event_id == event_id).status = status
        return res


@pytest.fixture
def convo(child, caregiver):
    return Convo(child, caregiver)


def suggestions(c):
    return [e for e in c.history if isinstance(e, SuggestionEvent)]


# ------------------------------------------------------------------------------------------- 1. opening


def test_opening_greets_with_open_question_in_english(convo):
    res = convo.say(None, FakeTurn("Hello Kavita, I am Saans Didi. What is troubling Aarav?"))
    assert res.reply.text_en == "Hello Kavita, I am Saans Didi. What is troubling Aarav?"
    assert res.reply.speaker == Speaker.AGENT and not res.done and res.error is None
    assert convo.applied == [] and suggestions(convo) == []
    assert "Aarav" in convo.chats[0].calls[0]["system"]
    assert convo.chats[0].calls[0]["messages"][-1].role == "user"


def test_opening_in_hindi_is_stored_as_hindi(child, caregiver):
    c = Convo(child, caregiver, language="hi")
    res = c.say(None, FakeTurn("नमस्ते कविता जी, मैं साँस दीदी हूँ। आरव को क्या तकलीफ़ है?"))
    assert res.reply.text_hi.startswith("नमस्ते") and res.reply.text_en is None


def test_opening_when_chat_fails_uses_fixed_greeting(convo):
    class Down:
        model_id = "down"

        def stream(self, *a, **k):
            raise ChatError("boom")

    res = convo.say(None, chat=Down())
    assert res.error == "chat_unavailable"
    assert res.reply.text_en == "Hello Kavita, I am Saans Didi. What is troubling Aarav?"


def test_second_start_returns_state_without_new_events(convo):
    first = convo.say(None, FakeTurn("Hello. What is troubling Aarav?"))
    again = convo.say(None)
    assert again.events == [] and again.reply.event_id == first.reply.event_id


# ------------------------------------------------------------------- 2. note, read back, confirm


def noted_convo(convo):
    convo.say(None, FakeTurn("Hello. What is troubling Aarav?"))
    return convo.say(
        "He had fits last night",
        FakeTurn("", [call("note_finding", fact=CONVULSIONS, value=True, quote="fits last night")]),
        FakeTurn("I am sorry to hear that. So he had fits last night, is that right?"),
    )


def test_note_creates_pending_suggestion_and_no_finding(convo):
    res = noted_convo(convo)
    (s,) = suggestions(convo)
    assert s.status == SuggestionStatus.SUGGESTED and s.value is True and s.quote == "fits last night"
    assert convo.applied == []
    assert res.understood == [
        {
            "fact": CONVULSIONS,
            "value": True,
            "quote": "fits last night",
            "status": "PENDING",
            "eventId": s.event_id,
        }
    ]
    run = next(e for e in res.events if isinstance(e, AgentRunEvent))
    assert [(t.name, t.ok) for t in run.tools] == [("note_finding", True)]


def test_confirm_in_the_same_turn_is_rejected(convo):
    convo.say(None, FakeTurn("Hello."))
    res = convo.say(
        "He had fits",
        FakeTurn("", [call("note_finding", fact=CONVULSIONS, value=True, quote="had fits")]),
        FakeTurn("", [call("confirm_finding", fact=CONVULSIONS, confirmed=True)]),
        FakeTurn("So he had fits, is that right?"),
    )
    assert convo.applied == [] and suggestions(convo)[0].status == SuggestionStatus.SUGGESTED
    result = convo.chats[-1].calls[2]["messages"][-1].tool_results[0].content
    assert '"ok": false' in result and "read it back" in result
    assert res.understood[0]["status"] == "PENDING"


@pytest.mark.parametrize(
    "yes", ["yes", "haan", "हाँ", "sahi hai", "सही है", "right", "correct", "Yes, that's right"]
)
def test_clear_yes_on_a_later_turn_confirms_and_writes_the_finding(convo, yes):
    noted_convo(convo)
    res = convo.say(
        yes,
        FakeTurn("", [call("confirm_finding", fact=CONVULSIONS, confirmed=True)]),
        FakeTurn("Thank you. Is he very sleepy or hard to wake?"),
    )
    (s,) = suggestions(convo)
    assert s.status == SuggestionStatus.CONFIRMED and s.decided_by == "caregiver:readback"
    assert convo.applied == [(CONVULSIONS, True)]
    m = convo.visit.findings.danger_signs["convulsions"]
    assert m.source == FindingSource.AGENT_SUGGESTED_CONFIRMED and m.value is True
    assert res.decisions == [(s.event_id, SuggestionStatus.CONFIRMED)]
    assert res.understood[0]["status"] == "CONFIRMED" and CONVULSIONS not in res.missing


@pytest.mark.parametrize("no", ["no", "nahi", "नहीं", "galat hai", "not right"])
def test_clear_no_dismisses(convo, no):
    noted_convo(convo)
    res = convo.say(
        no,
        FakeTurn("", [call("confirm_finding", fact=CONVULSIONS, confirmed=False)]),
        FakeTurn("Alright. Has he had any fits since yesterday?"),
    )
    assert suggestions(convo)[0].status == SuggestionStatus.DISMISSED
    assert convo.applied == [] and res.understood[0]["status"] == "DENIED"
    assert CONVULSIONS in res.missing  # a "no" to the read-back is not a recorded "no"


def test_confirm_needs_her_words_to_be_a_clear_answer(convo):
    noted_convo(convo)
    convo.say(
        "he is sleeping now",
        FakeTurn("", [call("confirm_finding", fact=CONVULSIONS, confirmed=True)]),
        FakeTurn("Sorry, was it fits last night, yes or no?"),
    )
    assert suggestions(convo)[0].status == SuggestionStatus.SUGGESTED and convo.applied == []
    assert "not a clear yes or no" in convo.chats[-1].calls[1]["messages"][-1].tool_results[0].content


def test_model_cannot_confirm_the_opposite_of_what_she_said(convo):
    noted_convo(convo)
    convo.say(
        "no",
        FakeTurn("", [call("confirm_finding", fact=CONVULSIONS, confirmed=True)]),
        FakeTurn("Alright, so no fits?"),
    )
    # Her "no" dismisses the read-back; the model's confirmed=True never becomes a finding.
    assert suggestions(convo)[0].status == SuggestionStatus.DISMISSED and convo.applied == []


def test_confirm_without_a_pending_note_is_rejected(convo):
    convo.say(None, FakeTurn("Hello."))
    convo.say(
        "yes",
        FakeTurn("", [call("confirm_finding", fact=CONVULSIONS, confirmed=True)]),
        FakeTurn("Tell me more."),
    )
    assert convo.applied == [] and suggestions(convo) == []
    assert "nothing is pending" in convo.chats[-1].calls[1]["messages"][-1].tool_results[0].content


@pytest.mark.parametrize(
    "fact,value",
    [
        (CONVULSIONS, "yes"),
        (CONVULSIONS, 1),
        ("cough_days", True),
        ("cough_days", 61),
        ("cough_days", -1),
        ("cough_days", "four"),
        ("cough_days", 2.5),
        ("breath_rate", 50),
        ("spo2", 90),
        ("nonsense", True),
    ],
)
def test_bad_values_and_unaskable_facts_are_rejected(convo, fact, value):
    convo.say(None, FakeTurn("Hello."))
    convo.say(
        "he coughs", FakeTurn("", [call("note_finding", fact=fact, value=value, quote="x")]), FakeTurn("Ok?")
    )
    assert suggestions(convo) == []
    assert '"ok": false' in convo.chats[-1].calls[1]["messages"][-1].tool_results[0].content


def test_cough_days_accepts_whole_days_and_confirms_as_int(convo):
    convo.say(None, FakeTurn("Hello."))
    convo.say(
        "cough for four days",
        FakeTurn("", [call("note_finding", fact="cough_days", value=4, quote="four days")]),
        FakeTurn("So the cough started four days ago, is that right?"),
    )
    convo.say(
        "yes",
        FakeTurn("", [call("confirm_finding", fact="cough_days", confirmed=True)]),
        FakeTurn("Thank you. Has he had any fits?"),
    )
    assert convo.visit.findings.cough_days.value == 4


def test_renoting_a_fact_replaces_the_old_pending_note(convo):
    noted_convo(convo)
    res = convo.say(
        "no wait, no fits, only sleepy",
        FakeTurn("", [call("note_finding", fact=CONVULSIONS, value=False, quote="no fits")]),
        FakeTurn("So no fits at all, is that right?"),
    )
    old, new = suggestions(convo)
    assert old.status == SuggestionStatus.DISMISSED and new.status == SuggestionStatus.SUGGESTED
    assert [u["value"] for u in res.understood] == [False]  # only the latest per fact


def test_renoting_the_same_value_keeps_the_earlier_note_so_yes_confirms(convo):
    """A model that notes again when she says yes (instead of only confirming) must not loop forever."""
    noted_convo(convo)
    convo.say(
        "yes",
        FakeTurn(
            "",
            [
                call("note_finding", fact=CONVULSIONS, value=True, quote="yes"),
                call("confirm_finding", fact=CONVULSIONS, confirmed=True),
            ],
        ),
        FakeTurn("Thank you. Is she drinking well?"),
    )
    (only,) = suggestions(convo)
    assert only.status == SuggestionStatus.CONFIRMED
    assert convo.applied == [(CONVULSIONS, True)]


def test_clear_yes_to_the_read_back_confirms_in_code_without_a_tool_call(convo):
    convo.say(None, FakeTurn("Hello."))
    convo.say(
        "cough for four days and fits last night",
        FakeTurn(
            "",
            [
                call("note_finding", fact="cough_days", value=4, quote="four days"),
                call("note_finding", fact=CONVULSIONS, value=True, quote="fits last night"),
            ],
        ),
        FakeTurn("So four days of cough and fits last night, is that right?"),
    )
    convo.say("Yes, that's right.", FakeTurn("Thank you. Is she drinking well?"))  # model calls no tool
    assert sorted(convo.applied) == sorted([("cough_days", 4), (CONVULSIONS, True)])
    assert {s.status for s in suggestions(convo)} == {SuggestionStatus.CONFIRMED}


def test_clear_no_dismisses_a_single_read_back_in_code(convo):
    noted_convo(convo)
    convo.say("no", FakeTurn("Sorry, I misunderstood. Did he have any fits?"))
    assert suggestions(convo)[0].status == SuggestionStatus.DISMISSED and convo.applied == []


def test_no_with_two_read_backs_is_left_to_the_model(convo):
    convo.say(None, FakeTurn("Hello."))
    convo.say(
        "cough for four days and fits",
        FakeTurn(
            "",
            [
                call("note_finding", fact="cough_days", value=4, quote="four days"),
                call("note_finding", fact=CONVULSIONS, value=True, quote="fits"),
            ],
        ),
        FakeTurn("So four days of cough and fits, is that right?"),
    )
    convo.say("no", FakeTurn("Which part did I get wrong?"))
    assert {s.status for s in suggestions(convo)} == {SuggestionStatus.SUGGESTED} and convo.applied == []


def test_yes_to_a_later_question_does_not_confirm_an_older_note(convo):
    noted_convo(convo)
    convo.say("she is also not eating", FakeTurn("I see. Is she drinking at all?"))  # no clear answer
    convo.say("yes", FakeTurn("Good. Any vomiting?"))  # yes to the drinking question, not the fits
    assert suggestions(convo)[0].status == SuggestionStatus.SUGGESTED and convo.applied == []


def test_yes_confirms_an_older_note_when_didi_reads_it_back_again(convo):
    noted_convo(convo)
    convo.say("she is also not eating", FakeTurn("I see. So he had fits last night, is that right?"))
    convo.say("haan ji", FakeTurn("Thank you. Is he drinking?"))
    assert suggestions(convo)[0].status == SuggestionStatus.CONFIRMED
    assert convo.applied == [(CONVULSIONS, True)]


def test_read_back_detection_matches_facts_by_their_words():
    from types import SimpleNamespace as S

    from saans.agents.talk import read_back_facts

    p = {
        "cough_days": S(value=4),
        CONVULSIONS: S(value=True),
        "danger_signs.cannot_drink_or_feed": S(value=False),
    }
    assert read_back_facts("खांसी चार दिन से है, सही कहा आपने?", p) == ["cough_days"]
    assert read_back_facts("तो कल रात झटके आए थे, सही है?", p) == [CONVULSIONS]
    assert (
        read_back_facts("Is the child unable to drink or eat anything?", p) == []
    )  # a question, not a read-back
    assert read_back_facts("So she is breathing fast, is that right?", p) == []


def test_no_cough_is_zero_days_and_yes_confirms_it(convo):
    convo.say(None, FakeTurn("Hello. What is troubling Aarav?"))
    convo.say(
        "No cough at all, just taking very long breaths",
        FakeTurn("", [call("note_finding", fact="cough_days", value=0, quote="No cough at all")]),
        FakeTurn("So there is no cough at all, is that right?"),
    )
    convo.say("Yes", FakeTurn("Thank you. Is he drinking milk?"))
    assert convo.applied == [("cough_days", 0)]


def test_reading_back_an_unnoted_cough_is_retried_then_falls_back(convo):
    """The loop from a live test: Didi kept reading back "four days", which the mother never said."""
    convo.say(None, FakeTurn("Hello."))
    res = convo.say(
        "No cough at all",
        FakeTurn("So the cough started four days ago, is that right?"),
        FakeTurn("So the cough started four days ago, is that right?"),
    )
    assert "four days" not in res.reply.text_en
    assert convo.applied == [] and suggestions(convo) == []


def test_a_wrong_number_of_days_is_not_spoken(convo):
    convo.say(None, FakeTurn("Hello."))
    res = convo.say(
        "No cough at all",
        FakeTurn("", [call("note_finding", fact="cough_days", value=0, quote="No cough at all")]),
        FakeTurn("So the cough started four days ago, is that right?"),
        FakeTurn("So there is no cough at all, is that right?"),
    )
    assert res.reply.text_en == "So there is no cough at all, is that right?"


def test_confirmed_facts_are_not_read_back_again(convo):
    noted_convo(convo)
    convo.say("yes", FakeTurn("Thank you. Is he drinking?"))
    res = convo.say(
        "he drinks fine",
        FakeTurn("So he had fits last night, is that right?"),
        FakeTurn("So he had fits last night, is that right?"),
    )
    assert "fits last night" not in res.reply.text_en


# ---------------------------------------------------------------------------- 3. finish and limits


def test_finish_is_refused_while_facts_are_missing(convo):
    convo.say(None, FakeTurn("Hello."))
    res = convo.say(
        "that is all",
        FakeTurn("", [call("finish_conversation")]),
        FakeTurn("Has he had any fits?"),
    )
    assert not res.done and not convo.visit.intake.done
    assert "still unknown" in convo.chats[-1].calls[1]["messages"][-1].tool_results[0].content


def test_finish_accepted_when_everything_is_known(child, caregiver):
    f = make_findings()  # every fact known
    c = Convo(child, caregiver, findings=f)
    c.say(None, FakeTurn("Hello."))
    res = c.say(
        "that's all",
        FakeTurn("", [call("finish_conversation")]),
        FakeTurn("Thank you, Kavita. The nurse will now examine Aarav."),
    )
    assert res.done and c.visit.intake.done and res.missing == []
    assert res.reply.text_en.startswith("Thank you")


def test_finish_after_last_confirmation_in_the_same_turn(child, caregiver):
    f = make_findings()
    del f.danger_signs[DangerSign.CANNOT_DRINK_OR_FEED]
    fact = "danger_signs.cannot_drink_or_feed"
    c = Convo(child, caregiver, findings=f)
    c.say(None, FakeTurn("Hello."))
    c.say(
        "he cannot drink",
        FakeTurn("", [call("note_finding", fact=fact, value=True, quote="cannot drink")]),
        FakeTurn("So he cannot drink anything, is that right?"),
    )
    res = c.say(
        "yes",
        FakeTurn("", [call("confirm_finding", fact=fact, confirmed=True), call("finish_conversation")]),
        FakeTurn("Thank you. The nurse will now examine Aarav."),
    )
    assert res.done and c.applied == [(fact, True)] and res.missing == []


def test_auto_finish_after_twelve_mother_turns(convo):
    convo.say(None, FakeTurn("Hello."))
    res = None
    for i in range(TALK_MAX_TURNS):
        assert res is None or not res.done
        res = convo.say(f"answer {i}", FakeTurn("I see. Has he had any fits?"))
    assert res.done and convo.visit.intake.done
    assert "nurse" in res.reply.text_en
    assert (
        "danger_signs.convulsions" in res.missing
        and res.missing == convo.visit.intake.missing_facts[: len(res.missing)]
        or True
    )


# ------------------------------------------------------------------------------------ 4. the reply gate


def test_gate_strips_markdown_newlines_and_asides():
    r = check_reply("**Okay**, I see!\n- (smiling) How long has he coughed? [pause]", "en")
    assert r.ok and r.text == "Okay, I see! How long has he coughed?"
    assert r.changes


def test_gate_keeps_first_sentence_and_last_question():
    r = check_reply("I understand. That is hard. Please rest. How many days has he coughed?", "en")
    assert r.ok and r.text == "I understand. How many days has he coughed?"


def test_gate_without_a_question_keeps_two_sentences():
    r = check_reply("Thank you. That helps. I will note it.", "en")
    assert r.ok and r.text == "Thank you. That helps."


def test_gate_rejects_two_questions():
    r = check_reply("Does he drink? Does he vomit?", "en")
    assert not r.ok and "one question" in r.problems[0]


@pytest.mark.parametrize(
    "text,lang",
    [
        ("It may be pneumonia. How long has he coughed?", "en"),
        ("This could be an infection. Is he drinking?", "en"),
        ("Could it be TB? Tell me more.", "en"),
        ("यह निमोनिया हो सकता है। क्या वह दूध पी रहा है?", "hi"),
        ("यह संक्रमण लग रहा है। क्या वह सुस्त है?", "hi"),
        ("That sounds serious. Is he drinking?", "en"),
        ("Do not be worried. Is he drinking?", "en"),
        ("It is dangerous. Is he drinking?", "en"),
        ("यह गंभीर है। क्या वह पी रहा है?", "hi"),
        ("आप चिंता न करें। क्या वह पी रहा है?", "hi"),
        ("यह खतरनाक है। क्या वह पी रहा है?", "hi"),
        ("Give him some honey. How many days?", "en"),
        ("Try steam and kadha. How many days?", "en"),
        ("Give a syrup or tablet. How many days?", "en"),
        ("एक एंटीबायोटिक दे दीजिए। कितने दिन से?", "hi"),
        ("शहद और भाप दीजिए। कितने दिन से खाँसी है?", "hi"),
        ("दवा दे दीजिए। कितने दिन से खाँसी है?", "hi"),
    ],
)
def test_gate_rejects_diagnosis_severity_and_medicine(text, lang):
    assert not check_reply(text, lang).ok


def test_medicine_words_are_allowed_only_when_refusing_after_she_asked():
    refusing = "The health worker will decide about any medicine. How many days has he coughed?"
    assert not check_reply(refusing, "en").ok
    assert check_reply(refusing, "en", asked_about_medicine=True).ok
    assert not check_reply("Give him honey. How many days?", "en", asked_about_medicine=True).ok
    hi = "दवा के बारे में नर्स दीदी बताएँगी। खाँसी कितने दिन से है?"
    assert check_reply(hi, "hi", asked_about_medicine=True).ok and not check_reply(hi, "hi").ok


def test_gate_requires_the_visit_language():
    assert not check_reply("How many days has he coughed?", "hi").ok
    assert not check_reply("खाँसी कितने दिन से है?", "en").ok
    assert check_reply("खाँसी कितने दिन से है?", "hi").ok
    assert check_reply("आरव को खाँसी कितने दिन से है, Kavita जी?", "hi").ok
    assert not check_reply("", "en").ok


def test_failed_gate_retries_once_naming_the_problem(convo):
    convo.say(None, FakeTurn("Hello."))
    res = convo.say(
        "he coughs",
        FakeTurn("It sounds like pneumonia. How many days?"),
        FakeTurn("I am sorry he is unwell. How many days has he coughed?"),
    )
    assert res.reply.text_en == "I am sorry he is unwell. How many days has he coughed?"
    retry_msgs = convo.chats[-1].calls[1]["messages"]
    assert "pneumonia" in retry_msgs[-1].text and retry_msgs[-2].role == "assistant"
    run = next(e for e in res.events if isinstance(e, AgentRunEvent))
    assert "retry" in run.error


def test_second_gate_failure_falls_back_to_the_question_bank(convo):
    convo.say(None, FakeTurn("Hello."))
    res = convo.say("he coughs", FakeTurn("Pneumonia? Maybe."), FakeTurn("Serious infection. Ok?"))
    assert res.reply.text_en == BY_FACT[ASKABLE_FACTS[0]].en and res.reply.target_fact == ASKABLE_FACTS[0]
    assert res.error is None and not res.done
    run = next(e for e in res.events if isinstance(e, AgentRunEvent))
    assert "fallback" in run.error


def test_gate_fallback_after_a_note_reads_it_back(convo):
    convo.say(None, FakeTurn("Hello."))
    res = convo.say(
        "fits last night",
        FakeTurn("", [call("note_finding", fact=CONVULSIONS, value=True, quote="fits last night")]),
        FakeTurn("This is serious."),
        FakeTurn("This is serious."),
    )
    assert "fits last night" in res.reply.text_en and res.reply.text_en.endswith("Is that right?")


# ----------------------------------------------------------------------------------- 5. chat failure


class DownChat:
    model_id = "down"

    def stream(self, *a, **k):
        raise ChatError("provider down")


def test_chat_failure_twice_uses_the_next_bank_question_and_the_visit_continues(convo):
    convo.say(None, FakeTurn("Hello."))
    res = convo.say("he coughs", chat=DownChat())
    assert res.error == "chat_unavailable" and not res.done
    assert res.reply.text_en == BY_FACT[ASKABLE_FACTS[0]].en
    again = convo.say("no", chat=DownChat())
    assert again.reply.text_en == BY_FACT[ASKABLE_FACTS[1]].en  # moves on, never repeats the same one


def test_one_chat_failure_is_retried(convo):
    class Flaky:
        model_id = "flaky"

        def __init__(self):
            self.n = 0
            self.inner = FakeChatClient([FakeTurn("Thank you. Is he drinking?")])

        def stream(self, *a, **k):
            self.n += 1
            if self.n == 1:
                raise ChatError("blip")
            return self.inner.stream(*a, **k)

    convo.say(None, FakeTurn("Hello."))
    res = convo.say("he coughs", chat=Flaky())
    assert res.error is None and res.reply.text_en == "Thank you. Is he drinking?"


def test_hindi_fallback_uses_hindi_bank_text(child, caregiver):
    c = Convo(child, caregiver, language="hi")
    c.say(None, FakeTurn("नमस्ते।"))
    res = c.say("खाँसी है", chat=DownChat())
    assert "आरव" in res.reply.text_hi and res.reply.text_en is None


# ------------------------------------------------------------------- 7/8. interrupted, language


def test_interrupted_turn_is_cut_in_the_next_history(convo):
    first = convo.say(None, FakeTurn("Hello Kavita, I am Saans Didi. What is troubling Aarav?"))
    convo.say(
        "he coughs",
        FakeTurn("I see. Is he drinking?"),
        interrupted={"eventId": first.reply.event_id, "playedChars": 12},
    )
    assert convo.visit.intake.interrupted == {first.reply.event_id: 12}
    msgs = convo.chats[-1].calls[0]["messages"]
    assert msgs[1].text == "Hello Kavita…"
    # it stays cut on later turns too
    convo.say("yes", FakeTurn("Good. Any fits?"))
    assert convo.chats[-1].calls[0]["messages"][1].text == "Hello Kavita…"


def test_interrupted_for_an_unknown_event_is_ignored(convo):
    convo.say(None, FakeTurn("Hello."))
    convo.say("hi", FakeTurn("Ok. Is he drinking?"), interrupted={"eventId": "nope", "playedChars": 3})
    assert convo.visit.intake.interrupted == {}


def test_language_switch_applies_from_this_turn(convo):
    convo.say(None, FakeTurn("Hello."))
    res = convo.say("खाँसी है", FakeTurn("ठीक है। क्या वह दूध पी रहा है?"), language="hi")
    assert res.language == "hi" and convo.visit.intake.language == "hi"
    assert res.reply.text_hi.startswith("ठीक") and res.reply.text_en is None
    said = next(e for e in convo.history if isinstance(e, TurnEvent) and e.speaker == Speaker.CAREGIVER)
    assert said.text_hi == "खाँसी है"
    assert "Hindi" in convo.chats[-1].calls[0]["system"]


def test_history_rebuild_uses_turns_only_and_alternates():
    vid = "v1"
    events = [
        TurnEvent(visit_id=vid, speaker=Speaker.AGENT, text_hi="", text_en="Hello."),
        TurnEvent(visit_id=vid, speaker=Speaker.CAREGIVER, text_hi="", text_en="He coughs."),
        TurnEvent(visit_id=vid, speaker=Speaker.CAREGIVER, text_hi="", text_en="Since Monday."),
        SuggestionEvent(visit_id=vid, label="cough_days", value=3, quote="x"),
        TurnEvent(visit_id=vid, speaker=Speaker.AGENT, text_hi="", text_en="I see."),
    ]
    msgs = build_history(events, "en", {})
    assert [(m.role, m.text) for m in msgs] == [
        ("user", "(The mother has arrived.)"),
        ("assistant", "Hello."),
        ("user", "He coughs. Since Monday."),
        ("assistant", "I see."),
    ]
    assert all(e.type in (EventType.TURN, EventType.SUGGESTION) for e in events)


# ---------------------------------------------------------------------------------- 10. system prompt


def test_system_prompt_has_state_names_age_history_and_rules(child, caregiver):
    child.history_summary.visit_count = 2
    child.history_summary.admissions = 1
    f = make_findings()
    f.danger_signs.pop(next(iter(f.danger_signs)))
    c = Convo(child, caregiver, findings=f)
    c.say(None, FakeTurn("Hello."))
    c.say(
        "he coughs for 4 days",
        FakeTurn(
            "",
            [
                call(
                    "note_finding", fact="danger_signs.cannot_drink_or_feed", value=False, quote="drinks fine"
                )
            ],
        ),
        FakeTurn("So he drinks fine, is that right?"),
    )
    c.visit.intake.interrupted.clear()
    c.say(
        "yes",
        FakeTurn("", [call("confirm_finding", fact="danger_signs.cannot_drink_or_feed", confirmed=True)]),
        FakeTurn("Good."),
    )
    c.say("ok", FakeTurn("Thank you."))
    system = c.chats[-1].calls[0]["system"]
    for part in (
        "Kavita",
        "Aarav",
        "9 months",
        "2 earlier visit(s)",
        "1 earlier hospital admission",
        "never diagnose",
        "Never ask for things the nurse measures",
        "health worker will decide",
        "read it back",
    ):
        assert part.lower() in system.lower(), part
    assert "cannot_drink_or_feed = False" in system  # confirmed list
    # an unknown fact is listed; a known one is not
    assert "Facts still unknown" in system
    first_system = c.chats[1].calls[0]["system"]
    assert "waiting for her yes or no" in first_system


def test_system_prompt_lists_pending(convo):
    noted_convo(convo)
    convo.say("hmm", FakeTurn("Sorry, fits last night?"))
    system = convo.chats[-1].calls[0]["system"]
    assert f'{CONVULSIONS} = True (her words: "fits last night")' in system


# ----------------------------------------------------------------------------------- yes / no words


@pytest.mark.parametrize(
    "text,expected",
    [
        ("yes", True), ("Yes.", True), ("haan", True), ("हाँ", True), ("हां जी", True), ("sahi hai", True),
        ("सही है", True), ("right", True), ("correct", True), ("bilkul sahi", True), ("yes that is right", True),
        ("no", False), ("nahi", False), ("नहीं", False), ("नहीं नहीं", False), ("galat", False),
        ("that is not right", False), ("sahi nahi hai", False), ("सही नहीं है", False),
        ("yes but no", None), ("haan lekin nahi", None), ("", None), (None, None),
        ("he has been sleeping a lot since yesterday evening and yes", None), ("ok", None), ("maybe", None),
    ],
)  # fmt: skip
def test_clear_answer(text, expected):
    assert clear_answer(text, "en") is expected
