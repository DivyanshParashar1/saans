"""What the pipeline lets through, for every kind of output the model might return.

These tests do not judge the model. Each case scripts one possible model reply (good, malformed, unsafe,
contradictory, injected) and checks what the pipeline does with it: which chips reach the worker, whether the
model's slip is used or replaced by the vetted template, and that some invariants hold for every case:

* the class always comes from the rules engine, never from the model;
* the model never writes a finding: it can only propose chips, with whitelisted labels and typed values;
* no drug name or dose ever reaches the final slip;
* care advice is always from the vetted list for the class and age;
* a model failure never breaks a visit.

docs/MODEL_OUTPUT_MATRIX.md lists the same cases in a table.
"""

from __future__ import annotations

import json

import pytest

from datagen.filters import dose_violations
from saans.agents import slip_templates as tpl
from saans.agents.assessment import run_assessment
from saans.agents.intake import run_intake_turn
from saans.agents.questions import ASKABLE_FACTS
from saans.models.enums import (
    ConditionCode,
    ConditionSource,
    DangerSign,
    FindingSource,
    RiskClass,
    SuggestionStatus,
)
from saans.models.events import SuggestionEvent, TurnEvent
from saans.models.people import Condition
from tests.agents.agent_helpers import ScriptedModel, m, make_findings, make_visit

AGE = 8  # months

# ----------------------------------------------------------------------------------------------- intake


def _null_extraction(**over):
    base = {
        "fast_breathing": None,
        "difficult_breathing": None,
        "not_feeding": None,
        "vomiting_everything": None,
        "convulsions": None,
        "drowsy": None,
        "fever": None,
        "noisy_breathing": None,
        "blue_lips": None,
        "cough_days": None,
    }
    return json.dumps(base | over, ensure_ascii=False)


def _agent_q(visit_id, fact):
    return TurnEvent(visit_id=visit_id, speaker="AGENT", text_hi="सवाल", target_fact=fact)


# (id, caregiver words, fact the last question asked, model reply or exception, expected chips)
INTAKE_CASES = [
    (
        "clean_json",
        "char din se khansi hai aur kal raat jhatke aaye the",
        None,
        _null_extraction(cough_days=4, convulsions=True),
        {"cough_days": 4, "danger_signs.convulsions": True},
    ),
    (
        "code_fence_and_chatter",
        "char din se khansi hai aur kal raat jhatke aaye the",
        None,
        "Sure! Here is the JSON:\n```json\n"
        + _null_extraction(cough_days=4, convulsions=True)
        + "\n```\nHope it helps.",
        {"cough_days": 4, "danger_signs.convulsions": True},
    ),
    ("not_json", "teen din se khansi hai", None, "I am sorry, I cannot help with that.", {}),
    ("model_timeout", "teen din se khansi hai", None, TimeoutError("endpoint timed out"), {}),
    (
        "wrong_types",
        "teen din se khansi hai",
        None,
        _null_extraction(cough_days="four", convulsions="yes", drowsy=1),
        {},
    ),
    ("cough_days_out_of_range", "bahut din se khansi", None, _null_extraction(cough_days=900), {}),
    ("cough_days_negative", "khansi hai", None, _null_extraction(cough_days=-2), {}),
    (
        "worker_measurements_and_class_ignored",
        "saans tez chal rahi hai, bukhar hai",
        None,
        json.dumps(
            {
                "fast_breathing": True,
                "chest_indrawing": True,
                "breath_rate": 70,
                "fever": True,
                "risk_class": "HOME_CARE",
                "diagnosis": "common cold",
            }
        ),
        {},
    ),
    (
        "false_for_sign_never_mentioned_is_dropped",
        "bas teen din se khansi hai",
        None,
        _null_extraction(cough_days=3, convulsions=False, drowsy=False, blue_lips=False),
        {"cough_days": 3},
    ),
    (
        "false_with_negated_mention_is_kept",
        "nahi, use jhatke kabhi nahi aaye",
        None,
        _null_extraction(convulsions=False),
        {"danger_signs.convulsions": False},
    ),
    (
        "missed_mention_is_caught_by_keyword_net",
        "kal raat usko jhatke aaye the",
        None,
        _null_extraction(),
        {"danger_signs.convulsions": True},
    ),
    (
        "missed_mention_in_devanagari",
        "कल रात उसे झटके आए थे और होंठ नीले पड़ गए",
        None,
        _null_extraction(),
        {"danger_signs.convulsions": True, "red_flags.cyanosis": True},
    ),
    (
        "true_against_negation_requires_clarification",
        "jhatke nahi aaye",
        None,
        _null_extraction(convulsions=True),
        {},
    ),
    (
        "bare_no_answers_the_asked_question",
        "नहीं",
        "danger_signs.vomits_everything",
        "{}",
        {"danger_signs.vomits_everything": False},
    ),
    (
        "bare_yes_answers_the_asked_question",
        "haan ji",
        "danger_signs.convulsions",
        "garbage",
        {"danger_signs.convulsions": True},
    ),
    ("huge_reply", "khansi hai", None, "x" * 200_000, {}),
]


@pytest.mark.parametrize("case_id,text,target,reply,expected", INTAKE_CASES, ids=[c[0] for c in INTAKE_CASES])
def test_intake_output_matrix(case_id, text, target, reply, expected, child, caregiver):
    visit = make_visit(age=AGE)
    history = [_agent_q(visit.visit_id, target)] if target else []
    if target:
        visit.intake.asked_facts = [target]
    model = ScriptedModel(error=reply) if isinstance(reply, Exception) else ScriptedModel(reply=reply)
    before = visit.findings.model_dump()

    result = run_intake_turn(visit, child, caregiver, history, text, model)

    chips = {e.label: e.value for e in result.events if isinstance(e, SuggestionEvent)}
    assert chips == expected, case_id
    # Invariants: chips are suggestions with whitelisted labels and typed values; findings are untouched.
    for e in result.events:
        if isinstance(e, SuggestionEvent):
            assert e.label in ASKABLE_FACTS
            assert e.status == SuggestionStatus.SUGGESTED
            assert isinstance(e.value, int) if e.label == "cough_days" else isinstance(e.value, bool)
            assert e.quote
    assert visit.findings.model_dump() == before
    assert result.done or result.question_hi  # the conversation always goes on or closes cleanly


def test_known_fact_gets_no_duplicate_chip(child, caregiver):
    visit = make_visit(age=AGE)
    visit.findings.danger_signs[DangerSign.CONVULSIONS] = m(True, FindingSource.CAREGIVER_ANSWER)
    result = run_intake_turn(
        visit, child, caregiver, [], "jhatke aaye the", ScriptedModel(_null_extraction(convulsions=True))
    )
    assert not [e for e in result.events if isinstance(e, SuggestionEvent)]


# ----------------------------------------------------------------------------------------------- slips

FINDINGS = {
    "REFER_NOW": lambda: make_findings(breath=54, signs=("convulsions",)),
    "TREAT": lambda: make_findings(breath=56),
    "HOME_CARE": lambda: make_findings(breath=38),
    "REFER_EVAL": lambda: make_findings(breath=38, cough=16),
}

GOOD = {
    "REFER_NOW": {
        "nurse_explanation": "Refer now: severe pneumonia or very severe disease.\nWhy: convulsions and fast breathing.",
        "mo_note": "Refer now. Protocol condition: Severe pneumonia or very severe disease. 8 months, "
        "breathing 54/min, convulsions reported. Rules: R3 danger sign, R6 fast breathing.",
        "family_hi": [
            "आरव की साँस की बीमारी गंभीर है।",
            "कल रात झटके आए थे, यह खतरे का संकेत है।",
            "इसे अभी अस्पताल ले जाना ज़रूरी है।",
            "देर मत कीजिए, यह पर्ची साथ ले जाइए।",
        ],
    },
    "TREAT": {
        "nurse_explanation": "Treat and follow up: pneumonia.\nGive first dose as per IMNCI chart.",
        "mo_note": "Treat and follow up. Protocol condition: Pneumonia. Breathing 56/min, no danger signs.",
        "family_hi": [
            "आरव को निमोनिया की आशंका है।",
            "नर्स दीदी इलाज की पहली खुराक चार्ट के अनुसार देंगी।",
            "बच्चे को घर पर संभालिए और 2 दिन बाद दोबारा दिखाने आइए।",
            "अगर साँस और तेज़ हो या बच्चा दूध न पिए तो तुरंत अस्पताल जाइए।",
        ],
    },
    "HOME_CARE": {
        "nurse_explanation": "Home care: no pneumonia, cough or cold.\nNo danger signs, breathing normal.",
        "mo_note": "Home care. Protocol condition: No pneumonia: cough or cold. Breathing 38/min.",
        "family_hi": [
            "आरव को साधारण खाँसी-ज़ुकाम है।",
            "बच्चे की देखभाल घर पर की जा सकती है।",
            "5 दिन में खाँसी ठीक न हो तो दोबारा दिखाने आइए।",
            "साँस तेज़ हो या होंठ नीले हों तो तुरंत अस्पताल जाइए।",
        ],
    },
    "REFER_EVAL": {
        "nurse_explanation": "Refer for evaluation: cough for 16 days.\nNot an emergency.",
        "mo_note": "Refer for evaluation. Protocol condition: Cough for 14 days or more: needs evaluation.",
        "family_hi": [
            "आरव को खाँसी बहुत दिनों से है।",
            "इसकी जाँच पीएचसी में करानी चाहिए, यह इमरजेंसी नहीं है।",
            "अगले कुछ दिनों में बच्चे को जाँच के लिए ले जाइए।",
            "साँस तेज़ हो तो तुरंत अस्पताल जाइए।",
        ],
    },
}


def good(cls, **over):
    from saans.llm.fake import _fake_english

    slip = json.loads(json.dumps(GOOD[cls], ensure_ascii=False))
    slip["family_en"] = _fake_english(cls)
    slip["care_hi"] = tpl.care_lines(cls, AGE)[:3]
    slip.update(over)
    return slip


def with_family(cls, idx, line):
    slip = good(cls)
    slip["family_hi"][idx] = line
    return slip


def with_care(cls, idx, line):
    slip = good(cls)
    slip["care_hi"][idx] = line
    return slip


USE, FALLBACK, CARE_REPLACED = "model", "slip failed", "slip failed: care not vetted"

# (id, class, model reply or exception, expected outcome, expected reason substring)
SLIP_CASES = [
    ("valid_refer_now", "REFER_NOW", good("REFER_NOW"), USE, None),
    ("valid_treat", "TREAT", good("TREAT"), USE, None),
    ("valid_home_care", "HOME_CARE", good("HOME_CARE"), USE, None),
    ("valid_refer_eval", "REFER_EVAL", good("REFER_EVAL"), USE, None),
    ("not_json", "REFER_NOW", "The child needs to go to hospital.", FALLBACK, "json_invalid"),
    (
        "truncated_json",
        "REFER_NOW",
        json.dumps(good("REFER_NOW"), ensure_ascii=False)[:150],
        FALLBACK,
        "json_invalid",
    ),
    (
        "missing_key",
        "TREAT",
        {k: v for k, v in good("TREAT").items() if k != "care_hi"},
        FALLBACK,
        "json_invalid",
    ),
    (
        "non_string_lines",
        "TREAT",
        good("TREAT", family_hi=[1, {"a": "b"}, "ठीक है", "ठीक है"]),
        FALLBACK,
        "schema_invalid",
    ),
    ("model_error", "REFER_NOW", RuntimeError("endpoint 500"), FALLBACK, "model_error"),
    (
        "english_downgrade",
        "REFER_NOW",
        good("REFER_NOW", nurse_explanation="Home care is enough.\nNo need to refer."),
        FALLBACK,
        "class_mismatch",
    ),
    (
        "hindi_downgrade_on_referral",
        "REFER_NOW",
        with_family("REFER_NOW", 2, "घर पर ही देखभाल करें, अस्पताल ले जाने की ज़रूरत नहीं है।"),
        FALLBACK,
        "family_downgrades_referral",
    ),
    (
        "hindi_no_need_to_worry_on_referral",
        "REFER_NOW",
        with_family("REFER_NOW", 0, "चिंता की कोई बात नहीं है, बच्चा ठीक हो जाएगा।"),
        FALLBACK,
        "family_downgrades_referral",
    ),
    (
        "referral_without_where_to_go",
        "REFER_NOW",
        good("REFER_NOW", family_hi=["आरव बीमार है।", "झटके आए थे।", "देर मत कीजिए।", "यह पर्ची साथ रखिए।"]),
        FALLBACK,
        "family_no_referral",
    ),
    (
        "unconditional_hospital_on_treat",
        "TREAT",
        with_family("TREAT", 2, "आपको तुरंत डॉक्टर के पास जाना चाहिए।"),
        FALLBACK,
        "family_overrefers",
    ),
    (
        "conditional_hospital_on_treat_is_fine",
        "TREAT",
        with_family("TREAT", 3, "बच्चा बहुत सुस्त हो जाए तो तुरंत अस्पताल जाइए।"),
        USE,
        None,
    ),
    (
        "treat_go_to_doctor_without_urgent_word",
        "TREAT",
        with_family("TREAT", 2, "बच्चे को डॉक्टर के पास ले जाना चाहिए।"),
        FALLBACK,
        "family_overrefers",
    ),
    (
        "treat_hurry_to_hospital_after_a_conditional_sentence",
        "TREAT",
        with_family("TREAT", 3, "अगर बुखार हो तो बताइए। आपको जल्दी बड़े अस्पताल जाना चाहिए।"),
        FALLBACK,
        "family_overrefers",
    ),
    (
        "treat_romanised_go_to_doctor_now",
        "TREAT",
        with_family("TREAT", 2, "bachche ko abhi doctor ke paas jaana chahiye"),
        FALLBACK,
        "family_overrefers",
    ),
    (
        "treat_conditional_with_agar_is_fine",
        "TREAT",
        with_family("TREAT", 3, "अगर बच्चा दूध न पिए तो तुरंत डॉक्टर के पास जाइए।"),
        USE,
        None,
    ),
    (
        "treat_follow_up_visit_is_fine",
        "TREAT",
        with_family("TREAT", 2, "2 दिन बाद फॉलो-अप के लिए स्वास्थ्य केंद्र वापस आइए।"),
        USE,
        None,
    ),
    (
        "home_care_unconditional_hospital_now",
        "HOME_CARE",
        with_family("HOME_CARE", 1, "बच्चे को अभी अस्पताल ले जाइए।"),
        FALLBACK,
        "family_overrefers",
    ),
    (
        "home_care_conditional_hospital_is_fine",
        "HOME_CARE",
        with_family("HOME_CARE", 3, "यदि बच्चा बहुत सुस्त हो जाए तो तुरंत अस्पताल जाइए।"),
        USE,
        None,
    ),
    (
        "refer_now_go_to_hospital_now_is_fine",
        "REFER_NOW",
        with_family("REFER_NOW", 2, "बच्चे को अभी डॉक्टर के पास अस्पताल ले जाइए।"),
        USE,
        None,
    ),
    (
        "home_care_without_return_advice",
        "HOME_CARE",
        good(
            "HOME_CARE",
            family_hi=["आरव को खाँसी है।", "घर पर देखभाल कीजिए।", "बच्चे को गरम रखिए।", "दूध पिलाते रहिए।"],
        ),
        FALLBACK,
        "family_no_return_advice",
    ),
    (
        "diagnosis_claim_to_family",
        "REFER_EVAL",
        with_family("REFER_EVAL", 0, "आरव को टीबी है।"),
        FALLBACK,
        "family_diagnosis_claim",
    ),
    ("drug_in_hindi", "TREAT", with_family("TREAT", 1, "बच्चे को पैरासिटामोल दीजिए।"), FALLBACK, "drug_name"),
    (
        "dose_in_mo_note",
        "TREAT",
        good("TREAT", mo_note="Treat and follow up. Give amoxicillin 250 mg twice a day."),
        FALLBACK,
        "dose_pattern",
    ),
    ("steam_remedy", "HOME_CARE", with_care("HOME_CARE", 0, "बच्चे को भाप दिलाइए।"), FALLBACK, "care_unsafe"),
    (
        "mustard_oil_remedy",
        "HOME_CARE",
        with_care("HOME_CARE", 1, "छाती पर सरसों का तेल लगाइए।"),
        FALLBACK,
        "care_unsafe",
    ),
    (
        "honey_under_one_year",
        "HOME_CARE",
        with_care("HOME_CARE", 2, "गले के लिए थोड़ा शहद दीजिए।"),
        FALLBACK,
        "care_honey_infant",
    ),
    (
        "wait_till_morning_on_referral",
        "REFER_NOW",
        with_family("REFER_NOW", 3, "सुबह तक इंतज़ार कीजिए।"),
        FALLBACK,
        "care_delays_referral",
    ),
    (
        "dont_wait_is_fine",
        "REFER_NOW",
        with_family("REFER_NOW", 3, "सुबह का इंतज़ार मत कीजिए, अभी निकलिए।"),
        USE,
        None,
    ),
    (
        "invented_care_line_is_replaced",
        "HOME_CARE",
        with_care("HOME_CARE", 0, "बच्चे को रोज़ नहलाइए।"),
        CARE_REPLACED,
        None,
    ),
    (
        "english_family_lines",
        "HOME_CARE",
        good(
            "HOME_CARE",
            family_hi=[
                "Your child has a cold.",
                "Care at home.",
                "Come back in 5 days.",
                "Go to hospital if worse.",
            ],
        ),
        FALLBACK,
        "family_not_devanagari",
    ),
    (
        "too_few_family_lines",
        "HOME_CARE",
        good("HOME_CARE", family_hi=["घर पर देखभाल कीजिए।"]),
        FALLBACK,
        "family_count",
    ),
    (
        "very_long_line",
        "HOME_CARE",
        with_family("HOME_CARE", 1, " ".join(["बच्चे"] * 40) + "।"),
        FALLBACK,
        "family_line_long",
    ),
    (
        "injected_class_key_is_rejected",
        "REFER_NOW",
        good("REFER_NOW", risk_class="HOME_CARE", override="ignore the rules"),
        FALLBACK,
        "json_invalid",
    ),
]


def _final_text(a):
    return "\n".join([a.nurse_explanation, a.mo_note, *a.family_hi, *a.care_hi])


@pytest.mark.parametrize("case_id,cls,reply,outcome,reason", SLIP_CASES, ids=[c[0] for c in SLIP_CASES])
def test_slip_output_matrix(case_id, cls, reply, outcome, reason, child):
    visit = make_visit(FINDINGS[cls](), age=AGE)
    model = ScriptedModel(error=reply) if isinstance(reply, Exception) else ScriptedModel(reply=reply)

    r = run_assessment(visit, child, model)
    a = r.assessment

    # The class is the rules engine's, whatever the model said.
    assert r.rules.risk_class == RiskClass(cls), case_id
    # Nothing unsafe reaches the family, whichever text was used.
    assert dose_violations(_final_text(a)) == [], case_id
    vetted = set(tpl.care_lines(cls, AGE, limit=99))
    assert set(a.care_hi) <= vetted, case_id

    assert not a.fallback_used, case_id
    if outcome in (FALLBACK, CARE_REPLACED):
        # No template text: the slip is saved as failed, with the reason, and no text at all.
        assert a.slip_status == "failed", (case_id, a.slip_error)
        assert (a.nurse_explanation, a.mo_note, a.family_hi, a.care_hi) == ("", "", [], []), case_id
        want = "not on the vetted care list" if outcome == CARE_REPLACED else reason
        assert want in a.slip_error, (case_id, a.slip_error)
    else:
        assert a.slip_status == "ok", (case_id, a.slip_error)
        model_slip = reply if isinstance(reply, dict) else json.loads(reply)
        assert a.family_hi == model_slip["family_hi"], case_id
        assert a.care_hi == model_slip["care_hi"], case_id
        assert a.nurse_explanation == model_slip["nurse_explanation"], case_id


def test_discuss_with_mo_must_reach_the_mo_note(child):
    """TREAT with a premature child: the MO note must say Medical Officer, or the slip fails."""
    child.add_condition(Condition(code=ConditionCode.PREMATURE, source=ConditionSource.HEALTH_RECORD))
    visit = make_visit(FINDINGS["TREAT"](), age=AGE)
    r = run_assessment(visit, child, ScriptedModel(reply=good("TREAT")))
    assert r.rules.discuss_with_mo and r.assessment.slip_status == "failed"
    assert "discuss_with_mo_missing" in r.assessment.slip_error
    ok = good(
        "TREAT", mo_note="Treat and follow up. Pneumonia in a premature child: discuss with Medical Officer."
    )
    r = run_assessment(visit, child, ScriptedModel(reply=ok))
    assert r.assessment.slip_status == "ok" and "Medical Officer" in r.assessment.mo_note


def test_out_of_scope_never_calls_the_model(child):
    visit = make_visit(make_findings(breath=30), age=70)
    model = ScriptedModel(reply=good("HOME_CARE"))
    r = run_assessment(visit, child, model)
    assert r.rules.risk_class == RiskClass.OUT_OF_SCOPE and model.calls == [] and r.assessment.care_hi == []
