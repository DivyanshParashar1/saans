"""Source contract for Android exam navigation and the talk API fields it relies on."""

from pathlib import Path

import pytest

from saans.agents.talk import _understood
from saans.api.findings import set_finding
from saans.models.enums import FindingSource, SuggestionStatus
from saans.models.events import SuggestionEvent
from saans.models.visit import Findings

KOTLIN = Path(__file__).resolve().parents[3] / "mobile/app/src/main/java/org/saans/check"


@pytest.mark.parametrize(
    ("field", "path", "value"),
    [
        ("danger_signs.cannot_drink_or_feed", ("dangerSigns", "cannot_drink_or_feed"), False),
        ("danger_signs.convulsions", ("dangerSigns", "convulsions"), True),
        ("cough_days", ("coughDays",), 3),
    ],
)
def test_confirmed_chip_matches_recorded_answer(field, path, value):
    findings = Findings()
    source = FindingSource.AGENT_SUGGESTED_CONFIRMED
    set_finding(findings, field, value, source, "worker")
    saved = findings.model_dump(mode="json", by_alias=True)
    for key in path:
        saved = saved[key]
    confirmed = SuggestionEvent(
        visit_id="v", event_id="01", label=field, value=value, quote="test", status=SuggestionStatus.CONFIRMED
    )
    (chip,) = _understood([confirmed])
    assert chip["fact"] == field and chip["status"] == "CONFIRMED"
    assert chip["value"] == saved["value"] == value
    assert saved["source"] == "AGENT_SUGGESTED_CONFIRMED"
    # A correction awaiting confirmation must prevent reuse of the old value.
    correction = confirmed.model_copy(update={"event_id": "02", "status": SuggestionStatus.SUGGESTED})
    assert _understood([correction, confirmed])[0]["status"] == "PENDING"


def test_android_filters_only_routine_exam_and_keeps_all_fields_editable():
    session = (KOTLIN / "Session.kt").read_text(encoding="utf-8")
    exam = (KOTLIN / "Exam.kt").read_text(encoding="utf-8")
    routine = (KOTLIN / "VisitPolicy.kt").read_text(encoding="utf-8")
    assert "field !in caregiverFields" in routine
    assert "field in missing" in routine and "field in changes" in routine
    assert 'chip.status == "CONFIRMED"' in routine
    assert 'saved.source == "AGENT_SUGGESTED_CONFIRMED"' in routine
    assert "saved.value.isNotBlank()" in routine
    assert "saved.value == chip.value" in routine
    assert (
        "examFields = routineQuestions(fields, missing, changes.keys, latest)" in session
        and "index == examFields.lastIndex" in session
    )
    assert "examFields = listOf(field)" in session
    assert "examFields[index]" in exam and "index<examFields.lastIndex" in exam
    review = exam.split("fun Session.Review()", 1)[1].split("fun Session.Result()", 1)[0]
    assert "fields.forEach" in review and "edit(f)" in review and "missing + fields.filter" in review
