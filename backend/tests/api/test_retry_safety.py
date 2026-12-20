"""Replay writes after an ambiguous network failure against the Lambda and moto DynamoDB."""

from uuid import uuid4

import pytest

from saans.models.enums import EventType


def test_lost_start_response_replays_current_visit_once(api):
    child = api.ids["child Diya childId"]
    body = {"childId": child, "requestId": str(uuid4())}
    status, original = api.call("POST", "/visits", body)
    assert status == 201
    vid = original["visitId"]
    status, updated = api.call(
        "PATCH", f"/visits/{vid}/findings", {"field": "spo2", "source": "MANUAL", "value": 97}
    )
    assert status == 200
    assert api.call("POST", "/visits", body) == (201, updated)
    assert [v.visit_id for v in api.store.child_visits(child)] == [vid]
    assert len(api.store.events(vid, EventType.STATUS)) == 1
    assert api.call("POST", "/visits", {**body, "childId": api.ids["child Aarav childId"]})[0] == 409
    assert api.call("POST", "/visits", {**body, "requestId": str(uuid4())})[1]["visitId"] != vid
    api.store.withdraw_consent(api.ids["caregiverId"], api.ids["consentId"])
    assert api.call("POST", "/visits", body)[0] == 400


@pytest.mark.parametrize("invalid", ["", "invalid", 4, None, {}, "00000000-0000-0000-0000-000000000000"])
def test_start_rejects_bad_request_id(api, invalid):
    child = api.ids["child Diya childId"]
    assert api.call("POST", "/visits", {"childId": child, "requestId": invalid})[0] == 400
    assert api.store.child_visits(child) == []


@pytest.mark.parametrize("field,value", [("tempC", 37.5), ("dangerSigns.convulsions", False)])
def test_replayed_patch_preserves_timestamp_version_and_audit(api, field, value):
    vid = api.start_visit()
    path = f"/visits/{vid}/findings"
    version = api.store.get_visit(vid).version
    body = {"field": field, "source": "MANUAL", "value": value}
    patch = {**body, "expectedVersion": version}
    status, updated = api.call("PATCH", path, patch)
    assert status == 200
    assert api.call("PATCH", path, patch) == (200, updated)
    assert api.call("PATCH", path, body) == (200, updated)
    assert api.call("PATCH", path, {**patch, "source": "COUNTED"})[0] == 409
    assert len(api.store.events(vid, EventType.EDIT)) == 1
    assert api.call("PATCH", path, {**body, "field": "spo2", "value": 98})[0] == 200
    assert api.call("PATCH", path, patch)[0] == 409


def test_concurrent_reservation_replays_winner_without_orphan_visit(api, monkeypatch):
    """Simulate a concurrent start committed between our initial read and the transaction."""
    from saans.db import tables as T

    child = api.ids["child Diya childId"]
    body = {"childId": child, "requestId": str(uuid4())}
    status, winner = api.call("POST", "/visits", body)
    assert status == 201
    events = api.store._t(T.VISIT_EVENTS)
    read = events.get_item
    reads = []

    def miss_first_read(**kwargs):
        reads.append(kwargs["Key"])
        return {} if len(reads) == 1 else read(**kwargs)

    monkeypatch.setattr(events, "get_item", miss_first_read)
    assert api.call("POST", "/visits", body) == (201, winner)
    assert len(reads) == 2
    assert [v.visit_id for v in api.store.child_visits(child)] == [winner["visitId"]]
    assert len(api.store.events(winner["visitId"], EventType.STATUS)) == 1
