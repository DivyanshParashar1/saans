from datetime import UTC, date, datetime

from saans.history import summarize
from saans.ids import new_id
from saans.models.enums import RiskClass
from saans.models.visit import RulesSnapshot, Visit


def _v(day: date, cls: RiskClass | None):
    v = Visit(
        visit_id=new_id(datetime(day.year, day.month, day.day, tzinfo=UTC)),
        child_id="c",
        caregiver_id="g",
        worker_id="w",
        facility_id="F",
        visit_date=day,
        age_months=10,
    )
    if cls:
        v.rules = RulesSnapshot(risk_class=cls, fired_rules=[], rules_version="t")
    return v


def test_summary_counts_last_12_months_and_skips_unassessed():
    visits = [
        _v(date(2025, 6, 1), RiskClass.TREAT),  # older than a year
        _v(date(2026, 2, 1), RiskClass.TREAT),
        _v(date(2026, 11, 1), RiskClass.REFER_NOW),
        _v(date(2026, 12, 16), None),  # abandoned before the rules ran
    ]
    s = summarize(visits, now=datetime(2026, 12, 17, tzinfo=UTC))
    assert s.visit_count == 3
    assert s.last_class == RiskClass.REFER_NOW
    assert s.episodes_12m == {RiskClass.TREAT: 1, RiskClass.REFER_NOW: 1}
    assert [r.date for r in s.recent] == [date(2026, 11, 1), date(2026, 2, 1), date(2025, 6, 1)]


def test_empty_history():
    assert summarize([], now=datetime(2026, 12, 17, tzinfo=UTC)).visit_count == 0
