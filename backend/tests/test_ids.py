from datetime import UTC, datetime

from saans.ids import id_time, new_id


def test_ids_are_strictly_increasing_within_a_millisecond():
    ids = [new_id() for _ in range(2000)]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert all(len(i) == 26 for i in ids)


def test_explicit_time_round_trips():
    at = datetime(2026, 12, 17, 10, 30, tzinfo=UTC)
    assert id_time(new_id(at)) == at


def test_calendar_days_are_india_days():
    from datetime import UTC, date, datetime

    from saans.ids import local_date

    # 00:30 IST on Dec 18 is still Dec 17 in UTC: the visit, the board and follow-ups must say Dec 18.
    assert local_date(datetime(2026, 12, 17, 19, 0, tzinfo=UTC)) == date(2026, 12, 18)
    assert local_date(datetime(2026, 12, 17, 18, 29, tzinfo=UTC)) == date(2026, 12, 17)


def test_referral_made_after_midnight_ist_is_on_that_days_board():
    from datetime import UTC, datetime

    from saans.models.visit import Referral
    from tests.test_visit import visit

    v = visit()
    v.referral = Referral(to_facility_id="PHC1", referred_at=datetime(2026, 12, 17, 19, 0, tzinfo=UTC))
    assert v.referral_to == "PHC1#2026-12-18"
