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
    assert r.assessment.fallback_used and r.assessment.care_hi == [] and r.assessment.escalations == []
    assert r.outputs is None


@pytest.mark.parametrize("reply", ["not json", "{}", '{"nurse_explanation": 1}', ""])
def test_bad_model_output_falls_back(child, reply):
    r = assess(child, CASES[RiskClass.REFER_NOW], model=ScriptedModel(reply))
    assert r.assessment.fallback_used and r.rules.risk_class == RiskClass.REFER_NOW
    assert "Refer now" in r.assessment.nurse_explanation
    assert any("template text used" in w for w in r.warnings)


def test_model_exception_falls_back(child):
    r = assess(child, CASES[RiskClass.TREAT], model=ScriptedModel(error=TimeoutError()))
    assert r.assessment.fallback_used and r.rules.risk_class == RiskClass.TREAT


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
def test_unsafe_model_slip_is_replaced(child, field, bad):
    kw = CASES[RiskClass.REFER_NOW]
    slip = slip_from_fake(child, kw)
    slip[field] = bad
    r = assess(child, kw, model=ScriptedModel(slip))
    assert r.assessment.fallback_used
    text = " ".join([*r.assessment.family_hi, *r.assessment.care_hi, r.assessment.mo_note])
    assert "भाप" not in text and "amoxicillin" not in text and "दवा दें" not in text
    assert r.rules.risk_class == RiskClass.REFER_NOW


def test_valid_model_slip_is_used_and_flags_appended(child):
    kw = dict(breath=49)  # near the 50/min threshold for 9 months
    slip = slip_from_fake(child, kw)
    slip["nurse_explanation"] = "Refer now. Severe pneumonia."  # the rules say home care
    r = assess(child, kw, model=ScriptedModel(slip))
    assert r.assessment.fallback_used  # model named the wrong class
    slip = slip_from_fake(child, kw)
    r = assess(child, kw, model=ScriptedModel(slip))
    assert not r.assessment.fallback_used
    assert Escalation.RECHECK_BREATH_COUNT in {e.code for e in r.assessment.escalations}
    assert "count again" in r.assessment.mo_note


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


def test_guardrail_pass_and_intervention(child):
    g = StubGuardrail()
    r = assess(child, CASES[RiskClass.REFER_NOW], guardrail=g)
    assert r.assessment.guardrail.action == "NONE" and not r.assessment.fallback_used
    assert g.seen == [*r.assessment.family_hi, *r.assessment.care_hi]
    r = assess(child, CASES[RiskClass.REFER_NOW], guardrail=StubGuardrail(intervene=True))
    assert r.assessment.guardrail.action == "GUARDRAIL_INTERVENED" and r.assessment.guardrail.blocked
    assert r.assessment.fallback_used and r.rules.risk_class == RiskClass.REFER_NOW
    r = assess(child, CASES[RiskClass.REFER_NOW], guardrail=StubGuardrail(error=True))
    assert r.assessment.fallback_used and r.assessment.guardrail is None


def test_speech_called_and_failure_tolerated(child):
    class Speech:
        def __init__(self, fail=False):
            self.fail, self.args = fail, None

        def render(self, visit_id, family, care):
            self.args = (visit_id, family, care)
            if self.fail:
                raise RuntimeError("polly down")
            from saans.models.visit import Outputs

            return Outputs(audio_key="a", family_page_key="b")

    s = Speech()
    r = assess(child, CASES[RiskClass.HOME_CARE], speech=s)
    assert r.outputs.audio_key == "a" and s.args[1] == r.assessment.family_hi
    r = assess(child, CASES[RiskClass.HOME_CARE], speech=Speech(fail=True))
    assert r.outputs is None and any("audio" in w for w in r.warnings)


def test_default_deps_unconfigured(monkeypatch):
    for k in ("GUARDRAIL_ID", "OUTPUT_BUCKET"):
        monkeypatch.delenv(k, raising=False)
    assert default_deps() == {"guardrail": None, "speech": None}


@pytest.mark.parametrize("age", [0, 1, 3, 7, 13, 30, 59])
@pytest.mark.parametrize("cls", ["REFER_URGENT", "REFER_NOW", "TREAT", "HOME_CARE", "REFER_EVAL"])
def test_template_text_passes_every_safety_filter(cls, age):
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
