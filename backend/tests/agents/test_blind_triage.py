import json

import pytest
from agent_helpers import ScriptedModel, make_findings, make_visit

from saans.agents.assessment import run_assessment
from saans.llm.fake import FakeModelClient


def predict(child, data):
    v = make_visit(make_findings(signs=['convulsions']))
    model = ScriptedModel(data)
    model.endpoint_name = "saans-medgemma-blind-1500-v1"
    r = run_assessment(v, child, FakeModelClient(), clinical=model)
    assert len(model.calls) == 1
    prompt = json.loads(model.calls[0][1][0]['content'])
    assert set(prompt) == {'age_months', 'sex', 'breath_rate', 'spo2', 'weight_kg', 'temp_c',
                           'cough_days', 'chest_indrawing', 'signs', 'history'}
    assert prompt['signs'] == ['convulsions']
    assert r.rules.risk_class == "REFER_NOW"
    assert r.assessment.slip_status == 'ok'
    return r.assessment


def test_blinded_match(child):
    a = predict(child,dict(risk="REFER_NOW", evidence=["convulsions"], checks=[]))
    o = a.clinical_opinion
    assert o.consistent_with_rules and o.predicted_risk == "REFER_NOW"
    assert o.reasoning == "convulsions"
    assert o.model_dump(by_alias=True)['predictedRisk'] == 'REFER_NOW'


def test_disagreement_not_shown_as_an_instruction(child):
    a = predict(child,dict(risk="HOME_CARE", evidence=["cough_days"], checks=[]))
    o = a.clinical_opinion
    assert not o.consistent_with_rules
    assert "home" not in o.probable_condition.lower()
    assert "differs" in a.mo_note


@pytest.mark.parametrize("bad", [
    {"risk":"INVALID"}, {"evidence":[]}, {"evidence":["cyanosis"]}, {"checks":["untrusted"]},
    {"checks":["HISTORY_RISK","HISTORY_RISK"]}, {"advice":"untrusted"}, {"risk":None},
])
def test_reject_bad_output_without_changing_decision(child,bad):
    a = predict(child,dict(risk="REFER_NOW",evidence=["convulsions"],checks=[]) | bad)
    assert a.clinical_opinion is None and a.clinical_status == 'failed'
