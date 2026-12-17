"""The child's history summary, rebuilt from their visits (pure function, no I/O)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta

from saans.models.enums import ConditionCode, ConditionSource, FollowUpOutcome, MoDiagnosis, MoDisposition
from saans.models.people import Condition, HistorySummary, VisitBrief
from saans.models.visit import Visit

RECENT_LIMIT = 5
PNEUMONIA_DIAGNOSES = frozenset({MoDiagnosis.PNEUMONIA, MoDiagnosis.SEVERE_PNEUMONIA})


def was_admitted(v: Visit) -> bool:
    return bool(
        (v.mo_review and v.mo_review.disposition == MoDisposition.ADMITTED)
        or (v.follow_up and v.follow_up.outcome == FollowUpOutcome.ADMITTED)
    )


def summarize(visits: Iterable[Visit], now: datetime) -> HistorySummary:
    """Abandoned visits and visits without a rules result are left out."""
    done = sorted((v for v in visits if v.rules is not None), key=lambda v: v.visit_id, reverse=True)
    if not done:
        return HistorySummary()
    last = done[0]
    year_ago = (now - timedelta(days=365)).date()
    return HistorySummary(
        visit_count=len(done),
        last_visit_id=last.visit_id,
        last_visit_at=last.started_at,
        last_class=last.rules.risk_class,
        last_diagnosis=last.mo_review.diagnosis if last.mo_review else None,
        last_outcome=last.follow_up.outcome if last.follow_up else None,
        episodes_12m=dict(Counter(v.rules.risk_class for v in done if v.visit_date >= year_ago)),
        admissions=sum(was_admitted(v) for v in done),
        recent=[
            VisitBrief(
                visit_id=v.visit_id,
                date=v.visit_date,
                age_months=v.age_months,
                risk_class=v.rules.risk_class,
                diagnosis=v.mo_review.diagnosis if v.mo_review else None,
                outcome=v.follow_up.outcome if v.follow_up else None,
            )
            for v in done[:RECENT_LIMIT]
        ],
    )


def derived_conditions(visits: Iterable[Visit]) -> list[Condition]:
    """A pneumonia admission recorded by the MO adds ``previous_pneumonia_admission`` to the child."""
    for v in sorted(visits, key=lambda v: v.visit_id):
        if was_admitted(v) and v.mo_review and v.mo_review.diagnosis in PNEUMONIA_DIAGNOSES:
            return [
                Condition(
                    code=ConditionCode.PREVIOUS_PNEUMONIA_ADMISSION,
                    source=ConditionSource.DERIVED_FROM_VISIT,
                    added_by_worker_id=v.mo_review.mo_worker_id,
                    source_visit_id=v.visit_id,
                )
            ]
    return []
