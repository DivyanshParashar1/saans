"""Android sync, family consent and facility boundaries against the in-memory DynamoDB tables."""

import pytest

from saans.db.repo import Conflict
from saans.models.enums import RiskClass

MO = "dev-mo-mehta"
ANM = "dev-anm-sunita"


def consent(api, child, care=True):
    status, data = api.call(
        "POST",
        "/consents",
        {
            "caregiverId": api.ids["caregiverId"],
            "childIds": [child],
            "scopes": {"careRecord": care, "trainingUse": False},
            "version": "v2",
            "method": "VOICE_PICTURE",
            "givenAt": "2050-01-01T12:00:00Z",
            "witnessWorkerId": MO,
        },
    )
    assert status == 201 and data["witnessWorkerId"] == ANM
    assert not data["givenAt"].startswith("2050")
    return data["consentId"]


def test_sibling_consent_and_stale_explicit_consent(api):
    diya = api.ids["child Diya childId"]
    aarav = api.ids["child Aarav childId"]
    initial = api.ids["consentId"]
    updated = consent(api, diya)
    status, data = api.call("GET", "/children", query={"phone": "9833333333"})
    assert status == 200 and "activeConsentId" not in data[0]["caregiver"]
    for child, cid, training in [(diya, updated, False), (aarav, initial, True)]:
        status, visit = api.call("POST", "/visits", {"childId": child})
        assert status == 201 and visit["consentId"] == cid and visit["trainingUse"] is training
    for child, cid in [(aarav, updated), (diya, initial)]:
        status, error = api.call("POST", "/visits", {"childId": child, "consentId": cid})
        assert status == 400 and error["error"]["consentRequired"] is True


def test_no_fallback_to_superseded_grant(api):
    child = api.ids["child Diya childId"]
    cid = consent(api, child)
    api.store.withdraw_consent(api.ids["caregiverId"], cid)
    for supplied in [{}, {"consentId": cid}, {"consentId": api.ids["consentId"]}]:
        status, error = api.call("POST", "/visits", {"childId": child, **supplied})
        assert status == 400 and error["error"]["consentRequired"] is True
    consent(api, child, care=False)
    assert api.call("POST", "/visits", {"childId": child})[0] == 400
    fresh = consent(api, child)
    assert api.call("POST", "/visits", {"childId": child, "consentId": fresh})[0] == 201


def test_consent_must_match_caregiver(api):
    status, other = api.call(
        "POST",
        "/caregivers",
        {"phone": "9833333333", "name": "Second family", "place": {"district": "D", "state": "UP"}},
    )
    assert status == 201
    status, _ = api.call(
        "POST",
        "/consents",
        {
            "caregiverId": other["caregiverId"],
            "childIds": [api.ids["child Diya childId"]],
            "scopes": {"careRecord": True},
            "version": "v1",
            "method": "SIGNATURE",
        },
    )
    assert status == 400


def test_cross_facility_denied(api):
    vid = api.start_visit()
    child = api.ids["child Aarav childId"]
    api.fill_required(vid)
    api.agents["risk"] = RiskClass.REFER_NOW
    assert api.call("POST", f"/visits/{vid}/assess")[0] == 200
    worker = api.store.get_worker(MO)
    worker.facility_id = "unrelated"
    api.store.put_worker(worker)
    assert api.call("GET", "/children", query={"phone": "9833333333"}, who=MO) == (200, [])
    for path in [
        f"/children/{child}",
        f"/children/{child}/visits",
        f"/caregivers/{api.ids['caregiverId']}",
        f"/visits/{vid}",
        f"/visits/{vid}/events",
    ]:
        assert api.call("GET", path, who=MO)[0] == 403
    for path in ["/board", "/follow-ups"]:
        assert api.call("GET", path, who=MO, query={"facilityId": api.ids["PHC facilityId"]})[0] == 403
    for endpoint in ["mo-review", "received", "follow-up", "assess"]:
        assert api.call("POST", f"/visits/{vid}/{endpoint}", {}, who=MO)[0] == 403
    assert api.call("POST", "/visits", {"childId": child}, who=MO)[0] == 403
    assert api.store.get_visit(vid).referral.status == "SENT"


def test_stale_drafts_and_duplicate_decisions(api):
    vid = api.start_visit()
    path = f"/visits/{vid}"
    version = api.store.get_visit(vid).version
    body = {"field": "spo2", "source": "MANUAL", "value": 97, "expectedVersion": version}
    assert api.call("PATCH", path + "/findings", body)[0] == 200
    for method, endpoint in [("PATCH", "findings"), ("POST", "assess"), ("POST", "talk")]:
        assert api.call(method, path + "/" + endpoint, {**body, "value": 91})[0] == 409
    assert api.call("PATCH", path + "/findings", {**body, "expectedVersion": True})[0] == 400
    assert api.store.get_visit(vid).findings.spo2.value == 97
    suggestions = api.add_suggestions(vid)
    chip = path + "/suggestions/" + suggestions[0]["eventId"]
    assert api.call("POST", chip, {"decision": "DISMISSED"})[0] == 200
    assert api.call("POST", chip, {"decision": "CONFIRMED"})[0] == 409
    assert api.store.get_visit(vid).findings.cough_days is None


def test_final_assessment_is_immutable_and_close_is_retryable(api):
    vid = api.start_visit()
    path = f"/visits/{vid}"
    chip = api.add_suggestions(vid)[0]
    for bad in ["CLOSED", "ASSESSED"]:
        assert api.call("POST", path + "/status", {"status": bad})[0] == 400
    api.fill_required(vid)
    result = api.call("POST", path + "/assess")[1]
    assert api.call("POST", path + "/assess")[1]["version"] == result["version"]
    for stage in ["ASSESSED", "CLOSED"]:
        if stage == "CLOSED":
            first = api.call("POST", path + "/status", {"status": "CLOSED"})[1]
            assert api.call("POST", path + "/status", {"status": "CLOSED"})[1]["version"] == first["version"]
        assert api.call("POST", path + "/status", {"status": "EXAM"})[0] == 400
        assert (
            api.call("PATCH", path + "/findings", {"field": "spo2", "value": 88, "source": "MANUAL"})[0]
            == 400
        )
        assert api.call("POST", path + "/suggestions/" + chip["eventId"], {"decision": "CONFIRMED"})[0] == 400
        assert api.store.get_visit(vid).findings.spo2.value == 96


def test_stale_follow_up_cannot_overwrite_newer_outcome(api):
    from saans.models.enums import FollowUpOutcome

    vid = api.start_visit()
    api.fill_required(vid)
    api.call("POST", f"/visits/{vid}/assess")
    stale = api.store.get_visit(vid)
    assert api.call("POST", f"/visits/{vid}/follow-up", {"outcome": "BETTER"})[0] == 200
    with pytest.raises(Conflict):
        api.store.record_follow_up(stale, FollowUpOutcome.WORSE, ANM)
    assert api.call("POST", f"/visits/{vid}/follow-up", {"outcome": "WORSE"})[0] == 400
    assert api.store.get_visit(vid).follow_up.outcome == "BETTER"


def test_duplicate_doctor_writes_do_not_reset_arrival(api):
    vid = api.start_visit()
    api.fill_required(vid)
    api.agents["risk"] = RiskClass.REFER_NOW
    api.call("POST", f"/visits/{vid}/assess")
    path = f"/visits/{vid}"
    first = api.call("POST", path + "/received", who=MO)[1]
    second = api.call("POST", path + "/received", who=MO)[1]
    assert first["version"] == second["version"]
    original = {"diagnosis": "PNEUMONIA", "disposition": "ADMITTED"}
    assert api.call("POST", path + "/mo-review", original, who=MO)[0] == 200
    assert api.call("POST", path + "/mo-review", {**original, "diagnosis": "OTHER"}, who=MO)[0] == 400
    assert api.call("POST", path + "/received", who=MO)[1]["referral"]["status"] == "ARRIVED"
    assert api.store.get_visit(vid).mo_review.diagnosis == "PNEUMONIA"


def test_rejected_write_does_not_create_a_false_edit(api, monkeypatch):
    vid = api.start_visit()

    def reject(visit, **kwargs):
        raise Conflict("concurrent update")

    monkeypatch.setattr(api.store, "save_visit", reject)
    status, _ = api.call(
        "PATCH", f"/visits/{vid}/findings", {"field": "spo2", "value": 97, "source": "MANUAL"}
    )
    assert status == 409
    assert api.call("GET", f"/visits/{vid}/events", query={"type": "EDIT"}) == (200, [])
