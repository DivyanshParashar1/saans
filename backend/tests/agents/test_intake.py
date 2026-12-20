from agent_helpers import ScriptedModel, m, make_findings, make_visit

from saans.agents.intake import bare_yes_no, parse_cough_days, quote_for, run_intake_turn
from saans.agents.questions import ASKABLE_FACTS, BY_FACT
from saans.llm.fake import FakeModelClient
from saans.models.enums import DangerSign, EventType, FindingSource, Speaker
from saans.models.events import SuggestionEvent, TurnEvent


def run(visit, child, caregiver, text, model=None, history=None):
    return run_intake_turn(visit, child, caregiver, history or [], text, model or FakeModelClient())


def agent_turn(res):
    return next(e for e in res.events if isinstance(e, TurnEvent) and e.speaker == Speaker.AGENT)


def test_start_greets_and_asks_urgent_sign_first(child, caregiver):
    v = make_visit(age=9)
    res = run(v, child, caregiver, None)
    assert res.target_fact == "danger_signs.cannot_drink_or_feed" and not res.done
    assert "कविता जी" in res.question_hi and "आरव" in res.question_hi
    assert res.question_hi.startswith("नमस्ते")
    assert v.intake.asked_facts == [res.target_fact]


def test_questions_follow_bank_order_and_never_repeat(child, caregiver):
    v = make_visit(age=9)
    history, order = [], []
    res = run(v, child, caregiver, None)
    while not res.done:
        order.append(res.target_fact)
        history += res.events
        res = run(v, child, caregiver, "पता नहीं", history=history)
        history += [e for e in res.events]
    assert order == [f for f in ASKABLE_FACTS if not f.startswith("infant_signs")]
    assert order[0].startswith("danger_signs") and order[-1] == "cough_days"
    assert v.intake.done


def test_skips_facts_in_findings_and_never_asks_measurements(child, caregiver):
    f = make_findings()
    f.cough_days = None
    f.red_flags.clear()
    v = make_visit(f, age=9)
    asked = []
    res = run(v, child, caregiver, None)
    hist = list(res.events)
    while not res.done:
        asked.append(res.target_fact)
        res = run(v, child, caregiver, "नहीं", model=ScriptedModel("{}"), history=hist)
        hist += res.events
    assert not any(a.startswith("danger_signs") for a in asked)  # all answered in findings
    assert asked == ["red_flags.cyanosis", "red_flags.cold_hands_and_feet",
                     "red_flags.gasping_or_irregular_breathing", "cough_days"]  # fmt: skip
    for banned in ("breath_rate", "spo2", "temp_c", "weight_kg", "chest_indrawing", "severe_malnutrition"):
        assert not any(banned in a for a in asked)


def test_infant_questions_only_under_two_months(child, caregiver):
    v = make_visit(age=1)
    facts = []
    res = run(v, child, caregiver, None)
    hist = list(res.events)
    while not res.done:
        facts.append(res.target_fact)
        res = run(v, child, caregiver, "नहीं", history=hist)
        hist += res.events
    assert "infant_signs.reduced_movement" in facts and "infant_signs.abnormal_temperature" in facts
    first = BY_FACT["danger_signs.cannot_drink_or_feed"]
    assert "माँ का दूध" in run(make_visit(age=1), child, caregiver, None).question_hi
    assert first.hi_infant


def test_extraction_creates_chips_with_quotes(child, caregiver):
    v = make_visit(age=9)
    res = run(v, child, caregiver, "बच्चे को झटके आए थे और तीन दिन से खाँसी है")
    chips = {e.label: e for e in res.events if isinstance(e, SuggestionEvent)}
    assert chips["danger_signs.convulsions"].value is True
    assert chips["cough_days"].value == 3
    assert "झटके" in chips["danger_signs.convulsions"].quote
    caregiver_turn = res.events[0]
    assert caregiver_turn.speaker == Speaker.CAREGIVER
    assert all(c.turn_ref == caregiver_turn.event_id for c in chips.values())
    # chipped facts are not asked again
    assert res.target_fact not in chips


def test_negative_answer_becomes_false_chip(child, caregiver):
    v = make_visit(age=9)
    res = run(v, child, caregiver, "झटके नहीं आए")
    chip = next(e for e in res.events if isinstance(e, SuggestionEvent))
    assert chip.label == "danger_signs.convulsions" and chip.value is False


def test_bare_yes_no_tied_to_last_question(child, caregiver):
    v = make_visit(age=9)
    first = run(v, child, caregiver, None)
    res = run(v, child, caregiver, "हाँ", model=ScriptedModel("{}"), history=list(first.events))
    chip = next(e for e in res.events if isinstance(e, SuggestionEvent))
    assert chip.label == first.target_fact and chip.value is True and chip.quote == "हाँ"
    assert bare_yes_no("नहीं जी।") is False and bare_yes_no("शायद") is None


def test_cough_days_answer(child, caregiver):
    assert parse_cough_days("3 दिन से") == 3 and parse_cough_days("दो हफ्ते") == 14
    assert parse_cough_days("पता नहीं") is None


def test_model_failure_gives_no_model_chips_and_intake_continues(child, caregiver):
    v = make_visit(age=9)
    res = run(v, child, caregiver, "खांसी है", model=ScriptedModel(error=RuntimeError("down")))
    assert not [e for e in res.events if isinstance(e, SuggestionEvent)]
    assert res.question_hi and not res.done
    # With the model down, a danger sign the mother names still becomes a chip (keyword net).
    res = run(make_visit(age=9), child, caregiver, "झटके आए", model=ScriptedModel(error=RuntimeError("down")))
    chips = {e.label: e.value for e in res.events if isinstance(e, SuggestionEvent)}
    assert chips == {"danger_signs.convulsions": True}


def test_junk_json_is_tolerated(child, caregiver):
    v = make_visit(age=9)
    raw = 'Sure! ```json\n{"convulsions": true, "cough_days": "4", "drowsy": "maybe",}\n``` hope that helps'
    res = run(v, child, caregiver, "बच्चे को दौरा पड़ा और चार दिन से खाँसी है", model=ScriptedModel(raw))
    chips = {e.label: e.value for e in res.events if isinstance(e, SuggestionEvent)}
    assert chips == {"danger_signs.convulsions": True, "cough_days": 4}
    res = run(make_visit(age=9), child, caregiver, "xyz", model=ScriptedModel("not json at all"))
    assert not [e for e in res.events if isinstance(e, SuggestionEvent)]


def test_stops_after_ten_turns(child, caregiver):
    v = make_visit(age=9)
    v.intake.turns = 9
    res = run(v, child, caregiver, "पता नहीं")
    assert res.done and res.question_hi is None and v.intake.turns == 10
    assert agent_turn(res).target_fact is None


def test_done_when_nothing_askable_left(child, caregiver):
    f = make_findings()
    for s in ("cyanosis", "cold_hands_and_feet", "gasping_or_irregular_breathing"):
        f.red_flags[s] = m(False, FindingSource.CAREGIVER_ANSWER)
    v = make_visit(f, age=9)
    res = run(v, child, caregiver, None)
    assert res.done and res.target_fact is None
    assert DangerSign  # imported for clarity of the fixture above
    assert all(e.type in (EventType.TURN, EventType.SUGGESTION) for e in res.events)


def test_quote_falls_back_to_whole_answer():
    assert quote_for("danger_signs.convulsions", "हाँ बच्चा ठीक नहीं") == "हाँ बच्चा ठीक नहीं"
    assert quote_for("danger_signs.convulsions", "खाना खाया, झटके आए") == "झटके आए"


def test_unsubstantiated_intake_values_are_dropped(child, caregiver):
    model = ScriptedModel('{"convulsions":true,"cough_days":4,"noisy_breathing":true}')
    for text in ("बच्चे को दौरा पड़ा", "She has coughing fits", "खाँसी के दौरे", "He whistles while playing"):
        result = run(make_visit(age=12), child, caregiver, text, model=model)
        chips = {event.label: event.value for event in result.events if isinstance(event, SuggestionEvent)}
        assert chips == ({"danger_signs.convulsions": True} if "पड़ा" in text else {})


def test_guarded_extra_signs_require_context_and_age(child, caregiver):
    text = "Haath aur pair thande hain, saans ruk ruk ke chalti hai, baby is moving less."
    for age in (0, 9):
        result = run(make_visit(age=age), child, caregiver, text, model=ScriptedModel("{}"))
        chips = {event.label: event.quote for event in result.events if isinstance(event, SuggestionEvent)}
        assert chips["red_flags.cold_hands_and_feet"] == "Haath aur pair thande hain"
        assert chips["red_flags.gasping_or_irregular_breathing"] == "saans ruk ruk ke chalti hai"
        assert ("infant_signs.reduced_movement" in chips) == (age == 0)


def test_direct_duration_is_a_whole_answer():
    for invalid in ("3.5 days", "4xyz", "3 or 4 days", "9" * 5000, "fever for three days"):
        assert parse_cough_days(invalid) is None
    assert parse_cough_days("तीन दिन से") == 3
