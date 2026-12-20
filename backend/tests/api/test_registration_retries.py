"""Registration retries after lost responses, against the local Lambda and DynamoDB."""

from uuid import uuid4

import pytest

from saans.db import tables as T

FAMILY = {"phone": "9844444444", "name": "Meena", "place": {"district": "Sitapur", "state": "UP"}}


def test_registration_chain_replays_without_duplicate_rows(api):
    key = str(uuid4())
    parent = {**FAMILY, "requestId": key}
    status, adult = api.call("POST", "/caregivers", parent)
    assert status == 201
    assert api.call("POST", "/caregivers", dict(reversed(parent.items()))) == (201, adult)
    assert api.call("POST", "/caregivers", {**parent, "name": "changed"})[0] == 409
    assert len(api.store.caregivers_by_phone(parent["phone"])) == 1
    cid = adult["caregiverId"]
    child = {
        "caregiverId": cid,
        "name": "Raju",
        "sex": "M",
        "dateOfBirth": "2025-01-10",
        "requestId": key,
        "conditions": [{"code": "premature", "source": "CAREGIVER_REPORTED"}],
    }
    status, kid = api.call("POST", "/children", child)
    assert status == 201, kid
    assert api.call("POST", "/children", child) == (201, kid)
    assert api.call("POST", "/children", {**child, "sex": "F"})[0] == 409
    assert len(api.store.children_of(cid)) == 1

    grant = {
        "caregiverId": cid,
        "childIds": [kid["childId"]],
        "scopes": {"careRecord": True},
        "version": "v2",
        "method": "VOICE_PICTURE",
        "requestId": key,
    }
    status, consent = api.call("POST", "/consents", grant)
    assert status == 201
    assert api.call("POST", "/consents", grant) == (201, consent)
    assert api.call("POST", "/consents", {**grant, "method": "SIGNATURE"})[0] == 409
    assert api.store.get_caregiver(cid).active_consent_id == consent["consentId"]
    assert api.call("POST", "/caregivers", parent)[1]["activeConsentId"] == consent["consentId"]
    later_request = {**grant, "requestId": str(uuid4())}
    _, later = api.call("POST", "/consents", later_request)
    assert later["consentId"] != consent["consentId"]
    assert api.call("POST", "/consents", grant)[0] == 409
    assert api.store.get_caregiver(cid).active_consent_id == later["consentId"]
    api.store.withdraw_consent(cid, later["consentId"])
    assert api.call("POST", "/consents", later_request)[0] == 409
    assert not api.store.get_consent(cid, later["consentId"]).active
    assert api.call("POST", "/consents", {**grant, "requestId": str(uuid4())})[0] == 201


def test_distinct_request_ids_allow_shared_phone_and_name(api):
    ids = {
        api.call("POST", "/caregivers", {**FAMILY, "requestId": str(uuid4())})[1]["caregiverId"]
        for _ in range(2)
    }
    assert len(ids) == 2


@pytest.mark.parametrize("invalid", [None, "bad", 4, []])
def test_registration_key_validation(api, invalid):
    assert api.call("POST", "/caregivers", {**FAMILY, "requestId": invalid})[0] == 400
    assert not api.store.caregivers_by_phone(FAMILY["phone"])


def test_losing_transaction_replays_winner_without_orphan(api, monkeypatch):
    body = {**FAMILY, "requestId": str(uuid4())}
    original = api.call("POST", "/caregivers", body)
    assert original[0] == 201
    markers = api.store._t(T.VISIT_EVENTS)
    read = markers.get_item
    reads = []

    def initially_missing(**kwargs):
        reads.append(kwargs["Key"])
        return {} if len(reads) == 1 else read(**kwargs)

    monkeypatch.setattr(markers, "get_item", initially_missing)
    assert api.call("POST", "/caregivers", body) == original
    assert len(reads) == 2
    assert len(api.store.caregivers_by_phone(body["phone"])) == 1
