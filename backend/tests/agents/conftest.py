import json
from datetime import date

import pytest

from saans.models.enums import (
    ConditionCode,
    ConditionSource,
    DangerSign,
    FindingSource,
    Relation,
    RiskClass,
    Sex,
)
from saans.models.people import Caregiver, Child, Condition, HistorySummary, Place
from saans.models.visit import Findings, Measured, Visit


def m(v, src=FindingSource.MANUAL):
    return Measured(value=v, source=src, by="w1")


class ScriptedModel:
    """Returns canned text (or raises) and records calls."""

    model_id = "scripted"

    def __init__(self, reply="", error: Exception | None = None):
        self.reply, self.error, self.calls = reply, error, []

    def generate(self, system, messages, max_tokens, temperature=0.0):
        self.calls.append((system, messages))
        if self.error:
            raise self.error
        return self.reply if isinstance(self.reply, str) else json.dumps(self.reply, ensure_ascii=False)


def make_findings(*, breath=40, spo2=97, temp=37.5, weight=9.0, cough=3, indrawing=False, signs=(), flags=()):
    f = Findings(
        breath_rate=m(breath),
        spo2=m(spo2),
        temp_c=m(temp),
        weight_kg=m(weight),
        cough_days=m(cough, FindingSource.CAREGIVER_ANSWER),
        chest_indrawing=m(indrawing),
    )
    for s in DangerSign:
        f.danger_signs[s] = m(s.value in signs, FindingSource.CAREGIVER_ANSWER)
    for s in flags:
        f.red_flags[s] = m(True, FindingSource.WORKER_OBSERVED)
    return f


def make_visit(findings=None, age=9, **over):
    base = dict(
        child_id="c1",
        caregiver_id="g1",
        worker_id="w1",
        facility_id="F1",
        visit_date=date(2026, 12, 17),
        age_months=age,
    )
    v = Visit(**(base | over))
    if findings is not None:
        v.findings = findings
    return v


@pytest.fixture
def caregiver():
    return Caregiver(
        caregiver_id="g1",
        phone="9876543210",
        name="Kavita",
        name_hi="कविता",
        relation=Relation.MOTHER,
        place=Place(district="Kangra", state="HP"),
        registered_by_worker_id="w1",
        registered_at_facility_id="F1",
    )


@pytest.fixture
def child():
    return Child(
        child_id="c1",
        caregiver_id="g1",
        name="Aarav",
        name_hi="आरव",
        sex=Sex.M,
        date_of_birth=date(2026, 3, 1),
    )


def add_condition(child, code=ConditionCode.PREMATURE):
    child.add_condition(Condition(code=code, source=ConditionSource.HEALTH_RECORD))


def history(**kw):
    return HistorySummary(**kw)


__all__ = ["RiskClass"]
