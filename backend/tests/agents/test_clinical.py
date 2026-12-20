import json

import pytest
from agent_helpers import ScriptedModel, make_findings, make_visit

from saans.agents.assessment import run_assessment, run_rules
from saans.agents.clinical import MO_NOTE_DIFFERS, build_case, clinical_opinion
from saans.llm.fake import FakeModelClient
from saans.models.enums import FindingSource, RiskClass

REFER_NOW = dict(signs=("convulsions",))
TREAT = dict(breath=55)

GOOD = {
    "probable_condition": "Severe pneumonia with a danger sign",
    "reasoning": "Convulsions with cough point to a serious illness needing urgent hospital care.",
    "precautions": ["Keep the child warm", "Keep the child upright", "Do not wait at home"],
}


def case_for(child, kw, age=9):
    visit = make_visit(make_findings(**kw), age=age)
    rules, _ = run_rules(visit, child)
    return visit, rules, build_case(visit, child, rules)


def test_case_has_only_stored_findings_with_sources(child):
    visit, rules, case = case_for(child, REFER_NOW)
    assert set(case) == {"age_months", "sex", "findings", "history", "rules"}
    assert case["age_months"] == 9 and case["sex"] == "M"
    assert case["findings"]["breath_rate"] == {"value": 40, "source": FindingSource.MANUAL.value}
    assert case["findings"]["danger_signs.convulsions"] == {
        "value": True,
        "source": FindingSource.CAREGIVER_ANSWER.value,
    }
    assert "pulse" not in case["findings"]  # never recorded, so never invented
    assert case["rules"]["class"] == "REFER_NOW"
    assert case["rules"]["fired"] and set(case["rules"]["fired"][0]) == {"id", "reason_en"}
    json.dumps(case)  # plain JSON


def test_valid_opinion_is_parsed(child):
    _, _, case = case_for(child, REFER_NOW)
    model = ScriptedModel(GOOD)
    op = clinical_opinion(model, case)
    assert op is not None and op.consistent_with_rules
    assert op.probable_condition.startswith("Severe pneumonia") and len(op.precautions) == 3
    assert op.model_id == "scripted" and op.latency_ms is not None
    assert "<case>" in model.calls[0][1][0]["content"] and "advisory" in model.calls[0][0]


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        "",
        "{}",
        {"probable_condition": "x", "reasoning": "y"},
        {**GOOD, "precautions": "keep warm"},
    ]
    + [{**GOOD, "precautions": [1]}, {**GOOD, "probable_condition": ""}],
)
def test_bad_reply_gives_none(child, reply):
    _, _, case = case_for(child, REFER_NOW)
    assert clinical_opinion(ScriptedModel(reply), case) is None


def test_model_error_gives_none(child):
    _, _, case = case_for(child, REFER_NOW)
    assert clinical_opinion(ScriptedModel(error=TimeoutError("down")), case) is None


def test_medicine_and_dose_precautions_are_dropped(child):
    _, _, case = case_for(child, REFER_NOW)
    reply = {
        **GOOD,
        "precautions": [
            "Give paracetamol",
            "Give 5 ml syrup",
            "Start an antibiotic",
            "Give the tablet twice a day",
            "Keep the child warm",
        ],
    }
    op = clinical_opinion(ScriptedModel(reply), case)
    assert op.precautions == ["Keep the child warm"]


def test_precautions_limited_and_clipped(child):
    _, _, case = case_for(child, REFER_NOW)
    reply = {
        **GOOD,
        "precautions": [f"Precaution {i} " + "x" * 400 for i in range(8)],
        "reasoning": "r" * 2000,
    }
    op = clinical_opinion(ScriptedModel(reply), case)
    assert len(op.precautions) == 4 and all(len(p) <= 200 for p in op.precautions)
    assert len(op.reasoning) <= 600


def test_medicine_in_reasoning_gives_none(child):
    _, _, case = case_for(child, REFER_NOW)
    assert clinical_opinion(ScriptedModel({**GOOD, "reasoning": "Give amoxicillin at once."}), case) is None


PLAYING_DOWN = [
    {"probable_condition": "Common cold", "reasoning": "Looks like a self-limiting cough."},
    {"probable_condition": "Cough", "reasoning": "No pneumonia, nothing serious."},
    {"probable_condition": "Viral upper respiratory infection", "reasoning": "Breathing is fine."},
    {"probable_condition": "Mild chest infection", "reasoning": "Can be watched."},
]


@pytest.mark.parametrize("cls,kw", [("REFER_NOW", REFER_NOW), ("REFER_EVAL", dict(cough=20))])
@pytest.mark.parametrize("down", PLAYING_DOWN)
def test_playing_down_a_referral_is_inconsistent(child, cls, kw, down):
    _, rules, case = case_for(child, kw)
    assert rules.cls.value == cls
    op = clinical_opinion(ScriptedModel({**down, "precautions": []}), case)
    assert op is not None and op.consistent_with_rules is False


def test_same_words_are_fine_when_the_class_is_not_a_referral(child):
    _, rules, case = case_for(child, TREAT)
    assert rules.cls == RiskClass.TREAT
    op = clinical_opinion(ScriptedModel({**PLAYING_DOWN[0], "precautions": []}), case)
    assert op.consistent_with_rules is True


# ---- inside the assessment


def assess(child, kw, writer=None, clinical=None, **deps):
    visit = make_visit(make_findings(**kw))
    return run_assessment(visit, child, writer or FakeModelClient(), clinical=clinical, **deps)


def test_inconsistent_opinion_flags_the_mo_note_and_never_changes_the_class(child):
    baseline = assess(child, REFER_NOW)
    down = {**PLAYING_DOWN[0], "precautions": ["Keep the child warm"]}
    r = assess(child, REFER_NOW, clinical=ScriptedModel(down))
    a = r.assessment
    assert r.rules.risk_class == baseline.rules.risk_class == RiskClass.REFER_NOW
    assert a.clinical_opinion is not None and a.clinical_opinion.consistent_with_rules is False
    assert MO_NOTE_DIFFERS in a.mo_note
    assert a.escalations == baseline.assessment.escalations
    assert a.family_hi == baseline.assessment.family_hi
    assert any("differs from the protocol class" in w for w in r.warnings)


def test_consistent_opinion_is_stored_but_isolated_from_family_writer(child):
    writer = ScriptedModel(FakeModelClient().generate("referral slip", _facts_messages(child), 100))
    opinion = {**GOOD, "precautions": ["Unique advisory marker"]}
    r = assess(child, REFER_NOW, writer=writer, clinical=ScriptedModel(opinion))
    a = r.assessment
    assert a.clinical_opinion.probable_condition == GOOD["probable_condition"]
    assert MO_NOTE_DIFFERS not in a.mo_note
    assert a.prompt_version == "inference-v3-bilingual-care-v2" and a.writer_model_id == "scripted"
    user = writer.calls[0][1][0]["content"]
    assert "<clinical_opinion>" not in user
    assert GOOD["probable_condition"] not in user and GOOD["reasoning"] not in user
    assert "Unique advisory marker" not in user
    baseline = ScriptedModel("invalid")
    assess(child, REFER_NOW, writer=baseline)
    assert writer.calls[0][:2] == baseline.calls[0][:2]
    assert a.clinical_opinion.precautions == opinion["precautions"]


@pytest.mark.parametrize(
    "precaution",
    [
        "No hospital referral is needed.",
        "Monitor at home and wait until tomorrow.",
        "Referral is not required.",
        "Delay the referral.",
        "Keep warm. " * 22 + "No need to refer.",
    ],
)
def test_precaution_contradiction_is_flagged_before_clipping(child, precaution):
    writer = ScriptedModel(FakeModelClient().generate("referral slip", _facts_messages(child), 100))
    opinion = {**GOOD, "precautions": [*GOOD["precautions"], precaution]}
    result = assess(child, REFER_NOW, writer=writer, clinical=ScriptedModel(opinion))
    assert result.rules.risk_class == RiskClass.REFER_NOW
    assert not result.assessment.clinical_opinion.consistent_with_rules
    assert MO_NOTE_DIFFERS in result.assessment.mo_note
    assert "<clinical_opinion>" not in writer.calls[0][1][0]["content"]


def _facts_messages(child):
    from datagen.prompts.inference import build_slip_messages
    from rules import Findings

    visit = make_visit(make_findings(**REFER_NOW))
    rules, _ = run_rules(visit, child)
    msgs = build_slip_messages(Findings.from_dict(visit.findings.to_rules_input(9)), rules, [])
    return msgs[1:]


@pytest.mark.parametrize(
    "clinical",
    [ScriptedModel("junk"), ScriptedModel(error=RuntimeError("endpoint down"))],
)
def test_clinical_failure_does_not_break_the_assessment(child, clinical):
    r = assess(child, REFER_NOW, clinical=clinical)
    assert r.rules.risk_class == RiskClass.REFER_NOW and not r.assessment.fallback_used
    a = r.assessment
    assert a.clinical_opinion is None and a.clinical_status == "failed" and a.clinical_error
    assert a.slip_status == "ok" and any(w.startswith("clinical opinion failed") for w in r.warnings)


def test_no_clinical_model_means_not_connected(child):
    r = assess(child, REFER_NOW)
    a = r.assessment
    assert a.clinical_opinion is None and a.clinical_status == "not_connected" and r.warnings == []


def test_old_stored_assessments_still_load():
    from saans.models.visit import Assessment

    a = Assessment.model_validate(
        {
            "protocolCondition": "p",
            "nurseExplanation": "n",
            "moNote": "m",
            "familyHi": [],
            "careHi": [],
            "modelId": "x",
            "promptVersion": "inference-v3",
        }
    )
    assert a.clinical_opinion is None and a.writer_model_id is None


@pytest.mark.parametrize(
    "bad",
    [
        {**GOOD, "override": "upstage"},
        {**GOOD, "reasoning": "a" * 700 + " Give amoxicillin."},
        "Untrusted advice " + json.dumps(GOOD),
    ],
)
def test_advisory_rejects_extra_fields_or_unsafe_text_before_clipping(child, bad):
    _, _, case = case_for(child, REFER_NOW)
    assert clinical_opinion(ScriptedModel(bad), case) is None
