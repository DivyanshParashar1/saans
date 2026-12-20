"""Keep the Android referral board aligned with the backend arrival fields."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from saans.models.enums import ReferralStatus
from saans.models.visit import Referral

DOCTOR = (
    Path(__file__).resolve().parents[3] / "mobile/app/src/main/java/org/saans/check/Doctor.kt"
).read_text(encoding="utf-8")


def test_android_wait_uses_referral_instant_and_suppresses_unusable_times():
    sent = datetime(2026, 12, 17, 23, 59, tzinfo=UTC)
    referral = Referral(to_facility_id="phc", referred_at=sent)
    wire = referral.model_dump(mode="json", by_alias=True, exclude_none=True)
    assert datetime.fromisoformat(wire["referredAt"]) == sent
    assert 'row.obj("referral").str("referredAt")' in DOCTOR
    assert "OffsetDateTime.parse(stamp).toInstant()" in DOCTOR
    assert DOCTOR.index("if (sent == null || sent > now) return") < DOCTOR.index(
        "Duration.between(sent, now).toMinutes()"
    )


def test_android_summary_and_cards_use_same_arrival_state():
    referral = Referral(to_facility_id="phc")
    assert referral.status == ReferralStatus.SENT
    referral.received_at = referral.referred_at + timedelta(minutes=25)
    wire = referral.model_dump(mode="json", by_alias=True, exclude_none=True)
    assert wire["receivedAt"]
    assert 'referral.str("receivedAt").isNotBlank()' in DOCTOR
    for status in (
        ReferralStatus.SENT,
        ReferralStatus.NOT_ARRIVED,
        ReferralStatus.RECEIVED,
        ReferralStatus.ARRIVED,
    ):
        assert f'"{status.value}"' in DOCTOR
    assert 'obj("moReview").length()==0 && !arrivalRecorded()' in DOCTOR
    assert "entries.count { it.awaitingArrival() }" in DOCTOR
    assert "val waiting = row.awaitingArrival()" in DOCTOR
    assert "if (!waiting) return" in DOCTOR
    assert "if (visit.awaitingArrival())" in DOCTOR
