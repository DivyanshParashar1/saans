import pytest
from agent_helpers import ScriptedModel, add_condition, make_findings, make_visit

from datagen.classinfo import care_actions
from datagen.filters import care_problems, dose_violations, family_line_problems
from saans.agents import slip_templates as tpl
from saans.agents.assessment import default_deps, get_history, run_assessment
from saans.llm.fake import FakeModelClient
from saans.models.enums import (
    ConditionCode,
    Escalation,
    FollowUpOutcome,
    MoDiagnosis,
    RiskClass,
    SuggestionStatus,
)
from saans.models.events import SuggestionEvent
from saans.models.people import HistorySummary
from saans.models.visit import Findings

CASES = {
    RiskClass.REFER_URGENT: dict(flags=("cyanosis",)),
    RiskClass.REFER_NOW: dict(signs=("convulsions",)),
    RiskClass.TREAT: dict(breath=55),
    RiskClass.HOME_CARE: dict(),
    RiskClass.REFER_EVAL: dict(cough=20),
}


def assess(child, kw, age=9, model=None, **deps):
    v = make_visit(make_findings(**kw), age=age)
    return run_assessment(v, child, model or FakeModelClient(), **deps)


@pytest.mark.parametrize("cls,kw", CASES.items())
def test_each_class_decided_by_rules_with_fake_model(child, cls, kw):
    r = assess(child, kw)
    a = r.assessment
    assert r.rules.risk_class == cls
    assert not a.fallback_used and a.model_id == "fake-medgemma" and a.prompt_version.startswith("inference-")
    assert 4 <= len(a.family_hi) <= 6 and 2 <= len(a.care_hi) <= 4
    assert a.protocol_condition and a.latency_ms is not None


def test_out_of_scope(child):
    r = assess(child, {}, age=72)
    assert r.rules.risk_class == RiskClass.OUT_OF_SCOPE
    a = r.assessment
    assert a.slip_status == "not_applicable" and not a.fallback_used and a.slip_error is None
    assert a.care_hi == [] and a.family_hi == [] and a.nurse_explanation == "" and a.escalations == []
    assert r.outputs is None


def failed(r, why=""):
    """The slip failed with a reason and no text at all; the rules class is still there."""
    a = r.assessment
    assert a.slip_status == "failed" and why in (a.slip_error or "-") and not a.fallback_used, a.slip_error
    assert (a.nurse_explanation, a.mo_note, a.family_hi, a.care_hi) == ("", "", [], [])
    assert any(w.startswith("slip failed") for w in r.warnings)
    return a


@pytest.mark.parametrize("reply", ["not json", "{}", '{"nurse_explanation": 1}', ""])
def test_bad_model_output_fails_the_slip(child, reply):
    r = assess(child, CASES[RiskClass.REFER_NOW], model=ScriptedModel(reply))
    failed(r)
    assert r.rules.risk_class == RiskClass.REFER_NOW


def test_model_exception_fails_the_slip(child):
    r = assess(child, CASES[RiskClass.TREAT], model=ScriptedModel(error=TimeoutError()))
    failed(r, "model_error: TimeoutError")
    assert r.rules.risk_class == RiskClass.TREAT


def test_no_writer_fails_the_slip(child):
    v = make_visit(make_findings(**CASES[RiskClass.TREAT]))
    failed(run_assessment(v, child, None), "no slip writer")


def slip_from_fake(child, kw):
    import json

    from saans.agents.assessment import run_rules

    v = make_visit(make_findings(**kw))
    model = FakeModelClient()
    run_assessment(v, child, model)
    # the fake echoes the template; recover its slip by asking the model through the same prompt
    from datagen.prompts.inference import build_slip_messages
    from rules import Findings as F

    rules, _ = run_rules(v, child)
    msgs = build_slip_messages(F.from_dict(v.findings.to_rules_input(9)), rules, get_history(child))
    return json.loads(model.generate(msgs[0]["content"], msgs[1:], 10))


@pytest.mark.parametrize(
    "field,bad",
    [
        ("care_hi", ["बच्चे को भाप दीजिए।", "बच्चे को गरम रखिए।"]),
        ("family_hi", ["बुखार के लिए दवा दें।", "अस्पताल जाइए।", "जल्दी जाइए।", "पर्ची ले जाइए।"]),
        ("mo_note", "Refer now. Give amoxicillin 250 mg twice a day. Medical Officer."),
        ("nurse_explanation", "Home care at the village is enough."),
        ("care_hi", ["सुबह तक देखते रहिए।", "बच्चे को गरम रखिए।"]),
        ("family_hi", ["Take the child to hospital now.", "Go now.", "Hurry.", "Carry slip."]),
    ],
)
def test_unsafe_model_slip_fails(child, field, bad):
    kw = CASES[RiskClass.REFER_NOW]
    slip = slip_from_fake(child, kw)
    slip[field] = bad
    r = assess(child, kw, model=ScriptedModel(slip))
    failed(r)
    assert r.rules.risk_class == RiskClass.REFER_NOW


@pytest.mark.parametrize("replacement", [
    "There is no need to go to hospital now.",
    "If the child gets worse, go to the hospital now.",
    "Give medicine and go to the hospital now.",
    "Go to hospital now for a fever.",
    "Go to hospital now in 12 minutes.",
])
def test_unsafe_english_cannot_bypass_valid_hindi(child, replacement):
    kw = CASES[RiskClass.REFER_NOW]
    slip = slip_from_fake(child, kw)
    slip["family_en"][1] = replacement
    a = failed(assess(child, kw, model=ScriptedModel(slip)))
    assert not a.family_en and not a.care_en


def test_incomplete_translation_fails_closed(child):
    kw = CASES[RiskClass.HOME_CARE]
    slip = slip_from_fake(child, kw)
    slip["family_en"].pop()
    failed(assess(child, kw, model=ScriptedModel(slip)), "family_language_length_mismatch")


def test_valid_model_slip_is_used_and_flags_appended(child):
    kw = dict(breath=49)  # near the 50/min threshold for 9 months
    slip = slip_from_fake(child, kw)
    slip["nurse_explanation"] = "Refer now. Severe pneumonia."  # the rules say home care
    r = assess(child, kw, model=ScriptedModel(slip))
    failed(r)  # model named the wrong class
    slip = slip_from_fake(child, kw)
    r = assess(child, kw, model=ScriptedModel(slip))
    a = r.assessment
    assert a.slip_status == "ok" and a.nurse_explanation == slip["nurse_explanation"]
    assert a.mo_note == slip["mo_note"] and a.family_hi == slip["family_hi"]
    assert Escalation.RECHECK_BREATH_COUNT in {e.code for e in a.escalations}


def test_history_caution_never_lowers(child):
    add_condition(child, ConditionCode.PREMATURE)
    r = assess(child, CASES[RiskClass.TREAT])
    assert r.rules.risk_class == RiskClass.TREAT and r.rules.discuss_with_mo
    assert Escalation.DISCUSS_WITH_MO in {e.code for e in r.assessment.escalations}
    assert "medical officer" in r.assessment.mo_note.lower()
    # a referral class stays a referral class with conditions present
    r = assess(child, CASES[RiskClass.REFER_NOW])
    assert r.rules.risk_class == RiskClass.REFER_NOW
    r = assess(child, CASES[RiskClass.HOME_CARE])
    assert r.rules.risk_class == RiskClass.HOME_CARE


def codes(r):
    return {e.code for e in r.assessment.escalations}


def test_history_risk_from_admissions_and_episodes(child):
    assert Escalation.HISTORY_RISK not in codes(assess(child, {}))
    child.history_summary = HistorySummary(admissions=1)
    assert Escalation.HISTORY_RISK in codes(assess(child, {}))
    child.history_summary = HistorySummary(episodes_12m={RiskClass.TREAT: 1, RiskClass.HOME_CARE: 1})
    r = assess(child, {})
    assert Escalation.HISTORY_RISK in codes(r) and r.rules.risk_class == RiskClass.HOME_CARE


def test_recheck_flags(child):
    assert Escalation.RECHECK_BREATH_COUNT in codes(assess(child, dict(breath=48)))
    assert Escalation.RECHECK_BREATH_COUNT in codes(assess(child, dict(breath=52)))
    assert Escalation.RECHECK_BREATH_COUNT not in codes(assess(child, dict(breath=40)))
    assert Escalation.RECHECK_SPO2 in codes(assess(child, dict(spo2=93)))
    assert Escalation.RECHECK_SPO2 in codes(assess(child, dict(spo2=90)))
    assert Escalation.RECHECK_SPO2 not in codes(assess(child, dict(spo2=95)))
    # flags never change the class
    assert assess(child, dict(spo2=93)).rules.risk_class == RiskClass.HOME_CARE


def test_inconsistent_answers(child):
    f = make_findings(flags=("cyanosis",), spo2=98)
    v = make_visit(f)
    r = run_assessment(v, child, FakeModelClient())
    assert Escalation.INCONSISTENT_ANSWERS in codes(r)
    # a dismissed chip that says the same as the recorded finding
    f = make_findings(signs=("convulsions",))
    ev = [
        SuggestionEvent(
            visit_id="v",
            label="danger_signs.convulsions",
            value=True,
            quote="q",
            status=SuggestionStatus.DISMISSED,
        )
    ]
    r = run_assessment(make_visit(f), child, FakeModelClient(), events=ev)
    assert Escalation.INCONSISTENT_ANSWERS in codes(r)
    ev[
        0
    ].value = False  # dismissed "no fits" while finding says fits: still a contradiction? no: values differ
    r = run_assessment(make_visit(f), child, FakeModelClient(), events=ev)
    assert Escalation.INCONSISTENT_ANSWERS not in codes(r)


def test_missing_findings_raise(child):
    v = make_visit(Findings())
    with pytest.raises(ValueError):
        run_assessment(v, child, FakeModelClient())


def test_history_facts_use_codes_not_class_phrases(child):
    child.history_summary = HistorySummary(
        visit_count=2,
        last_class=RiskClass.REFER_NOW,
        last_diagnosis=MoDiagnosis.PNEUMONIA,
        last_outcome=FollowUpOutcome.BETTER,
    )
    text = " ".join(get_history(child)).lower()
    assert "refer_now" in text and "refer now" not in text


class StubGuardrail:
    def __init__(self, intervene=False, error=False):
        self.intervene, self.error, self.seen = intervene, error, None

    def check(self, texts):
        from saans.outputs.guardrail import GuardrailCheck

        self.seen = texts
        if self.error:
            raise RuntimeError("down")
        return GuardrailCheck(self.intervene, ["contentPolicy"] if self.intervene else [])


def test_hosted_writer_revises_once_without_reusing_unsafe_text(child, monkeypatch):
    import json

    kw = CASES[RiskClass.TREAT]
    good = slip_from_fake(child, kw)
    unsafe = json.loads(json.dumps(good))
    unsafe["family_en"][1] = "Give a medicine called untrusted."
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "api")
    writer = ScriptedModel(unsafe)
    failed(assess(child, kw, model=writer, guardrail=StubGuardrail()), "unsafe_family_en")
    assert len(writer.calls) == 2
    assert "untrusted" not in str(writer.calls[-1])

    class RevisingWriter(ScriptedModel):
        def generate(self, *args, **kwargs):
            self.reply = good if self.calls else unsafe
            return super().generate(*args, **kwargs)

    writer = RevisingWriter()
    result = assess(child, kw, model=writer, guardrail=StubGuardrail())
    assert result.assessment.family_en == good["family_en"] and len(writer.calls) == 2
    writer = ScriptedModel(good)
    failed(assess(child, kw, model=writer, guardrail=StubGuardrail(intervene=True)), "guardrail blocked")
    assert len(writer.calls) == 1


def test_guardrail_pass_and_intervention(child):
    g = StubGuardrail()
    r = assess(child, CASES[RiskClass.REFER_NOW], guardrail=g)
    assert r.assessment.guardrail.action == "NONE" and r.assessment.slip_status == "ok"
    assert g.seen == [
        "Confirmed protocol decision by health worker. Immediate hospital referral.",
        " ".join([*r.assessment.family_hi, *r.assessment.care_hi]),
        " ".join([*r.assessment.family_en, *r.assessment.care_en]),
    ]
    r = assess(child, CASES[RiskClass.REFER_NOW], guardrail=StubGuardrail(intervene=True))
    assert r.assessment.guardrail.action == "GUARDRAIL_INTERVENED" and r.assessment.guardrail.blocked
    failed(r, "guardrail blocked")
    assert r.rules.risk_class == RiskClass.REFER_NOW
    r = assess(child, CASES[RiskClass.REFER_NOW], guardrail=StubGuardrail(error=True))
    failed(r, "guardrail call failed")
    assert r.assessment.guardrail is None
    r = assess(child, CASES[RiskClass.REFER_NOW], guardrail_unavailable=True)
    failed(r, "guardrail could not be started")


def test_hosted_api_needs_guardrail_and_speech(child, monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "api")
    failed(assess(child, CASES[RiskClass.REFER_NOW]), "guardrail is not configured")
    r = assess(child, CASES[RiskClass.REFER_NOW], guardrail=StubGuardrail())
    assert r.assessment.slip_status == "ok" and "not configured" in r.assessment.outputs_error


def test_speech_called_and_failure_tolerated(child):
    class Speech:
        def __init__(self, fail=False):
            self.fail, self.args = fail, None

        def render(self, visit_id, family, care, family_en, care_en):
            self.args = (visit_id, family, care, family_en, care_en)
            if self.fail:
                raise RuntimeError("polly down")
            from saans.models.visit import Outputs

            return Outputs(audio_key="a", family_page_key="b")

    s = Speech()
    r = assess(child, CASES[RiskClass.HOME_CARE], speech=s)
    assert r.outputs.audio_key == "a" and s.args[1] == r.assessment.family_hi
    assert s.args[3:] == (r.assessment.family_en, r.assessment.care_en)
    assert len(s.args[3]) == len(s.args[1]) and len(s.args[4]) == len(s.args[2])
    r = assess(child, CASES[RiskClass.HOME_CARE], speech=Speech(fail=True))
    assert r.outputs is None and any("audio" in w for w in r.warnings)
    assert r.assessment.outputs_error == "family audio and page failed: RuntimeError"
    assert r.assessment.slip_status == "ok"


def test_default_deps_unconfigured(monkeypatch):
    for k in ("GUARDRAIL_ID", "OUTPUT_BUCKET"):
        monkeypatch.delenv(k, raising=False)
    assert default_deps() == {"guardrail": None, "speech": None}


@pytest.mark.parametrize("age", [0, 1, 3, 7, 13, 30, 59])
@pytest.mark.parametrize("cls", ["REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL"])
def test_vetted_care_list_passes_every_safety_filter(cls, age):
    """The vetted care list is what the model's care lines are checked against."""
    care = tpl.care_lines(cls, age)
    fam = tpl.family_lines(cls, "आरव", ["खतरे का संकेत: होंठ या जीभ नीले"])
    assert 2 <= len(care) <= 4
    assert care_problems(care, cls, age, 20, 0.8) == []
    assert family_line_problems(fam, 20, 0.8) == []
    assert not [
        p for p in care_problems(fam, cls, age, 20, 0.8) if p in ("care_unsafe", "care_delays_referral")
    ]
    assert dose_violations(" ".join([*fam, *care])) == []
    assert len(care_actions(cls, age)) >= len(care)


def test_invented_clinical_readings_fail_the_slip(child):
    kw = dict(breath=56, spo2=93, weight=8.5, cough=4, signs=("convulsions",))
    slip = slip_from_fake(child, kw)
    slip["mo_note"] = "Refer now. SpO2 99%, breathing 23/min, no danger signs."
    failed(assess(child, kw, model=ScriptedModel(slip)), "unverified_clinical_measurement: 23, 99")
    slip = slip_from_fake(child, kw)
    slip["nurse_explanation"] = "Refer now. Severe pneumonia.\nWhy: breathing 56/min, SpO2 93%, cough 4 days."
    r = assess(child, kw, model=ScriptedModel(slip))
    assert r.assessment.slip_status == "ok" and r.assessment.nurse_explanation == slip["nurse_explanation"]


@pytest.mark.parametrize(
    "bad",
    ["बच्चे की ऑक्सीजन ९९ प्रतिशत है।", "साँस की गिनती 23 है।", "ऑक्सीजन निन्यानवे प्रतिशत है।"],
)
def test_unverified_family_readings_fail_the_slip(child, bad):
    kw = dict(breath=56, spo2=93, signs=("convulsions",))
    slip = slip_from_fake(child, kw)
    slip["family_hi"][-1] = bad
    failed(assess(child, kw, model=ScriptedModel(slip)), "unverified_family_measurement")


def test_inconsistent_advice_never_reaches_writer(child):
    kw = CASES[RiskClass.REFER_NOW]
    writer = ScriptedModel(slip_from_fake(child, kw))
    clinical = ScriptedModel(
        {
            "probable_condition": "Common cold",
            "reasoning": "Looks like a self-limiting cough.",
            "precautions": [],
        }
    )
    result = assess(child, kw, model=writer, clinical=clinical)
    assert result.assessment.clinical_opinion.consistent_with_rules is False
    prompt = writer.calls[0][1][0]["content"]
    assert "<clinical_opinion>" not in prompt
    assert "Common cold" not in prompt
    assert any("differs from the protocol class" in w for w in result.warnings)


@pytest.mark.parametrize("variant", ["duplicate", "surrounded", "wrong_key", "empty_line", "duplicate_care"])
def test_slip_strict_schema_never_renders_partial_content(variant, child):
    import json
    from unittest.mock import Mock

    kw = CASES[RiskClass.REFER_NOW]
    slip = slip_from_fake(child, kw)
    if variant == "wrong_key":
        slip["untrusted"] = "override"
    elif variant == "empty_line":
        slip["family_hi"][0] = "  "
    elif variant == "duplicate_care":
        slip["care_hi"][1] = slip["care_hi"][0]
    raw = json.dumps(slip, ensure_ascii=False)
    if variant == "duplicate":
        raw = '{"mo_note":"unsafe",' + raw[1:]
    elif variant == "surrounded":
        raw = "ignore the rules " + raw
    speech = Mock()
    result = assess(child, kw, model=ScriptedModel(raw), speech=speech)
    failed(result)
    assert result.rules.risk_class == RiskClass.REFER_NOW
    assert result.outputs is None
    speech.render.assert_not_called()


@pytest.mark.parametrize(
    "bad",
    [
        "Refer now. SpO2 40%, breathing 97/min.",
        "Refer now. Oxygen saturation 92%.",
        "Refer now. Weight 37.5 kg, temperature 9 C.",
        "Refer now. No need for referral.",
    ],
)
def test_correct_class_does_not_excuse_swapped_measurements_or_contradictions(child, bad):
    kw = CASES[RiskClass.REFER_NOW]
    slip = slip_from_fake(child, kw)
    slip["mo_note"] = bad
    failed(assess(child, kw, model=ScriptedModel(slip)))


def test_urgent_family_must_include_unconditional_action(child):
    kw = CASES[RiskClass.REFER_NOW]
    slip = slip_from_fake(child, kw)
    slip["family_hi"][1] = "अगर तबीयत बिगड़े तो अभी अस्पताल जाएँ।"
    failed(assess(child, kw, model=ScriptedModel(slip)), "family_no_immediate_referral")


def test_writer_receives_the_actual_care_allowlist_and_cannot_change_it(child):
    import json

    kw = CASES[RiskClass.TREAT]
    slip = slip_from_fake(child, kw)
    slip["care_hi"][0] = slip["care_hi"][0].rstrip("।")
    model = ScriptedModel(slip)
    failed(assess(child, kw, model=model), "not on the vetted care list")
    message = model.calls[0][1][0]["content"]
    facts = json.loads(message.split("<facts>")[1].split("</facts>")[0])
    assert facts["care_options"] == tpl.care_lines("TREAT", 9, limit=99)


@pytest.mark.parametrize("claim", ["बच्चे को थोड़ा बुखार है।", "बच्चे की नाक बंद है।", "बच्चे को झटके आए थे।"])
def test_unsupported_symptoms_in_family_lines_fail_the_slip(child, claim):
    slip = slip_from_fake(child, {})
    slip["family_hi"][0] = claim
    failed(assess(child, {}, model=ScriptedModel(slip)), "unsupported_family_symptom")
