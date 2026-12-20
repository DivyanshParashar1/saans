"""Partial failures must not split a finding from its suggestion or its audit record."""

import pytest

from saans.api import app
from saans.api.local import seed
from saans.chat.fake import FakeTurn
from saans.db.repo import Conflict
from saans.models.enums import EventType, SuggestionStatus
from saans.models.events import EditEvent
from tests.api.test_talk_route import Talk, note


@pytest.fixture
def talk(store, monkeypatch):
    monkeypatch.setattr(app, "_store", store)
    return Talk(store, seed(store), monkeypatch)


@pytest.mark.parametrize("mode", ["manual", "heard"])
@pytest.mark.parametrize("fault", ["cancel", "response_lost"])
def test_decision_and_finding_cannot_diverge(talk, monkeypatch, mode, fault):
    vid = talk.visit()
    path = f"/visits/{vid}"
    talk.script(note(), FakeTurn("Is the child drinking?"))
    status, result = talk.talk(vid, {"text": "he had fits"})
    assert status == 200
    event_id = result["understood"][0]["eventId"]
    version = result["visit"]["version"]
    before = talk.store.events(vid)

    client = talk.store._db.meta.client
    transact = client.transact_write_items

    def fail(**kwargs):
        decision = kwargs["TransactItems"][-1]["Update"]
        assert decision["Key"]["sk"] == f"SUGGESTION#{event_id}"
        if fault == "cancel":
            # Fail the condition on the last action, after the visit and edits in the batch.
            decision["ExpressionAttributeValues"][":pending"] = "already changed"
            return transact(**kwargs)
        transact(**kwargs)
        raise TimeoutError("Lost HTTP response after commit")

    def submit():
        if mode == "heard":
            return talk.talk(vid, {"text": "yes", "heardEventId": result["reply"]["eventId"]})
        return talk.call("POST", path + f"/suggestions/{event_id}", {"decision": "CONFIRMED"})

    with monkeypatch.context() as patch:
        patch.setattr(client, "transact_write_items", fail)
        if fault == "cancel":
            assert submit()[0] == 409
        else:
            with pytest.raises(TimeoutError):
                submit()

    saved = talk.store.get_visit(vid)
    if fault == "cancel":
        assert saved.version == version
        assert not saved.findings.danger_signs
        assert talk.store.events(vid) == before
        assert submit()[0] == 200
    saved = talk.store.get_visit(vid)
    assert saved.version == version + 1
    assert saved.findings.danger_signs["convulsions"].value is True
    assert len(talk.store.events(vid, EventType.EDIT)) == 1
    (chip,) = talk.store.events(vid, EventType.SUGGESTION)
    assert chip.status == SuggestionStatus.CONFIRMED
    assert chip.decided_by and chip.decided_at
    assert talk.call("POST", path + f"/suggestions/{event_id}", {"decision": "DISMISSED"})[0] == 409
    if mode == "heard":
        assert saved.complaint.transcript.endswith("\nyes")
        assert len(talk.store.events(vid, EventType.TURN)) == 4


def test_patch_retry_after_lost_response_has_exactly_one_edit(api, monkeypatch):
    vid = api.start_visit()
    path = f"/visits/{vid}/findings"
    version = api.store.get_visit(vid).version
    body = {"expectedVersion": version, "field": "spo2", "source": "MANUAL", "value": 94}
    client = api.store._db.meta.client
    transact = client.transact_write_items

    def commit_then_timeout(**kwargs):
        transact(**kwargs)
        raise TimeoutError("Lost response")

    with monkeypatch.context() as patch:
        patch.setattr(client, "transact_write_items", commit_then_timeout)
        with pytest.raises(TimeoutError):
            api.call("PATCH", path, body)

    status, replay = api.call("PATCH", path, body)
    assert status == 200 and replay["version"] == version + 1
    (edit,) = api.store.events(vid, EventType.EDIT)
    assert (edit.field, edit.to_value) == ("spo2", 94)


def test_no_audit_event_on_stale_version_and_no_double_decision(api):
    vid = api.start_visit()
    stale = api.store.get_visit(vid)
    old_version = stale.version
    api.add_suggestions(vid)
    edit = EditEvent(visit_id=vid, field="spo2", to_value=94, by="anm")
    with pytest.raises(Conflict):
        api.store.save_visit(stale, events=[edit])
    assert stale.version == old_version and not api.store.events(vid, EventType.EDIT)

    chip = api.store.events(vid, EventType.SUGGESTION)[0]
    fresh = api.store.get_visit(vid)
    api.store.decide_suggestion(vid, chip.event_id, SuggestionStatus.DISMISSED, "anm")
    with pytest.raises(Conflict):
        api.store.save_visit(
            fresh,
            events=[edit],
            decisions=[(chip.event_id, SuggestionStatus.CONFIRMED, "another-worker")],
        )
    assert api.store.get_visit(vid).version == fresh.version
    assert not api.store.events(vid, EventType.EDIT)
    assert api.store.events(vid, EventType.SUGGESTION)[0].status == SuggestionStatus.DISMISSED
