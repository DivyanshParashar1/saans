from datetime import UTC, datetime

from saans.ids import id_time, new_id


def test_ids_are_strictly_increasing_within_a_millisecond():
    ids = [new_id() for _ in range(2000)]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert all(len(i) == 26 for i in ids)


def test_explicit_time_round_trips():
    at = datetime(2026, 12, 17, 10, 30, tzinfo=UTC)
    assert id_time(new_id(at)) == at
