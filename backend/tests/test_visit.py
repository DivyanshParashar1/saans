import importlib.util
import sys
from datetime import date
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from saans.models.enums import DangerSign, FindingSource, RedFlag, RiskClass
from saans.models.events import StatusEvent, SuggestionEvent, TurnEvent, VisitEvent
from saans.models.visit import Findings, Measured, MissingFindings, Referral, RulesSnapshot, Visit

ENGINE = Path(__file__).resolve().parents[2] / "datagen" / "rules" / "engine.py"


def _engine():
    spec = importlib.util.spec_from_file_location("rules_engine_v", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def m(v, src=FindingSource.MANUAL):
    return Measured(value=v, source=src, by="w1")


def full_findings(**over):
    f = Findings(
        breath_rate=m(52, FindingSource.COUNTED),
        spo2=m(95),
        temp_c=m(38.2),
        weight_kg=m(8.4),
        cough_days=m(3, FindingSource.CAREGIVER_ANSWER),
        chest_indrawing=m(False, FindingSource.WORKER_OBSERVED),
        danger_signs={s: m(False, FindingSource.CAREGIVER_ANSWER) for s in DangerSign},
        red_flags={s: m(False, FindingSource.WORKER_OBSERVED) for s in RedFlag},
    )
    return f.model_copy(update=over)


def visit(**over):
    base = dict(
        child_id="c",
        caregiver_id="g",
        worker_id="w",
        facility_id="F1",
        visit_date=date(2026, 12, 17),
        age_months=9,
    )
    return Visit(**(base | over))


def test_missing_facts_drive_intake():
    f = Findings()
    miss = f.missing(age_months=1)
    assert (
        "breath_rate" in miss
        and "danger_signs.convulsions" in miss
        and "infant_signs.reduced_movement" in miss
    )
    assert not any(x.startswith("infant_signs") for x in f.missing(age_months=9))
    f.danger_signs[DangerSign.CONVULSIONS] = m(False, FindingSource.CAREGIVER_ANSWER)
    assert "danger_signs.convulsions" not in f.missing(age_months=9)


def test_rules_input_feeds_the_engine():
    eng = _engine()
    f = full_findings()
    f.danger_signs[DangerSign.CONVULSIONS] = m(True, FindingSource.CAREGIVER_ANSWER)
    f.danger_signs[DangerSign.VOMITS_EVERYTHING] = m(False, FindingSource.CAREGIVER_ANSWER)
    inp = f.to_rules_input(age_months=9)
    assert inp["danger_signs"] == ["convulsions"]
    result = eng.classify(eng.Findings.from_dict(inp)).to_dict()
    snap = RulesSnapshot.from_engine(result, rules_version="test")
    assert snap.risk_class == RiskClass.REFER_NOW
    assert snap.fired_rules


def test_rules_input_needs_required_findings():
    with pytest.raises(ValueError, match="breath_rate"):
        Findings(spo2=m(95)).to_rules_input(age_months=9)


def test_unanswered_sign_blocks_the_rules():
    """An unanswered danger sign must never be read as 'absent'."""
    f = full_findings()
    del f.danger_signs[DangerSign.CANNOT_DRINK_OR_FEED]
    with pytest.raises(MissingFindings) as e:
        f.to_rules_input(age_months=9)
    assert e.value.missing == ["danger_signs.cannot_drink_or_feed"]
    f.chest_indrawing = None
    with pytest.raises(MissingFindings, match="chest_indrawing"):
        f.to_rules_input(age_months=9)


def test_infant_signs_required_only_under_two_months():
    f = full_findings()
    f.to_rules_input(age_months=9)
    with pytest.raises(MissingFindings, match="infant_signs.reduced_movement"):
        f.to_rules_input(age_months=1)


def test_index_attributes_are_sparse_and_computed():
    v = visit()
    d = v.model_dump(by_alias=True, mode="json", exclude_none=True)
    assert "referralTo" not in d and "followUpDue" not in d
    v.rules = RulesSnapshot(risk_class=RiskClass.TREAT, fired_rules=[], rules_version="t")
    v.follow_up = v.plan_follow_up()
    v.referral = Referral(to_facility_id="PHC1")
    d = v.model_dump(by_alias=True, mode="json", exclude_none=True)
    assert d["followUpDue"] == "2026-12-19" and d["followUpFacilityId"] == "F1"
    assert d["referralTo"].startswith("PHC1#")
    assert Visit.model_validate(d).follow_up.due_date == date(2026, 12, 19)


def test_follow_up_and_referral_by_class():
    v = visit()
    for cls, days, refer in [
        (RiskClass.TREAT, 2, False),
        (RiskClass.HOME_CARE, 5, False),
        (RiskClass.REFER_NOW, None, True),
    ]:
        v.rules = RulesSnapshot(risk_class=cls, fired_rules=[], rules_version="t")
        fu = v.plan_follow_up()
        assert (fu.due_date - v.visit_date).days == days if days else fu is None
        assert v.needs_referral() is refer


def test_events_round_trip_by_type():
    adapter = TypeAdapter(VisitEvent)
    events = [
        TurnEvent(visit_id="v", speaker="AGENT", text_hi="खांसी कितने दिन से है?", target_fact="cough_days"),
        SuggestionEvent(visit_id="v", label="cough_days", value=4, quote="char din se"),
        StatusEvent(visit_id="v", from_status="INTAKE", to_status="EXAM"),
    ]
    for e in events:
        d = e.model_dump(by_alias=True, mode="json")
        assert adapter.validate_python(d) == e
    assert events[0].sk.startswith("TURN#")
    assert events[2].model_dump(by_alias=True)["to"] == "EXAM"
