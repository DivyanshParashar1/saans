"""Referral routing, receiving-clinician scope and data minimization."""

import pytest

from saans.db.repo import NotFound
from saans.models.enums import RiskClass
from saans.models.visit import Complaint, Outputs
from tests.api.conftest import ANM, MO


@pytest.mark.parametrize("destination", [None, "", "self", "nonexistent", "missing-origin"])
def test_unresolved_route_keeps_assessment_and_never_sends(api, monkeypatch, destination):
    vid = api.start_visit()
    api.fill_required(vid)
    api.agents["risk"] = RiskClass.REFER_URGENT
    origin_id = api.ids["sub-centre facilityId"]
    origin = api.store.get_facility(origin_id)
    if destination == "missing-origin":
        read = api.store.get_facility

        def missing_origin(fid):
            if fid == origin_id:
                raise NotFound("facility")
            return read(fid)

        monkeypatch.setattr(api.store, "get_facility", missing_origin)
    else:
        origin.referral_facility_id = origin_id if destination == "self" else destination
        api.store.put_facility(origin)

    path = f"/visits/{vid}"
    for method, suffix in (("POST", "/assess"), ("GET", ""), ("POST", "/assess")):
        status, record = api.call(method, path + suffix)
        assert status == 200 and record["rules"]["riskClass"] == "REFER_URGENT"
        assert record["referralRouting"] == "UNRESOLVED" and record["assessment"]["familyHi"]
        assert "referral" not in record and "referralTo" not in record
        assert "toFacilityName" not in record["display"]
    assert api.call("GET", "/board", who=MO) == (200, [])
    assert api.call("GET", path, who=MO)[0] == 403
    assert api.call("POST", path + "/received", who=MO)[0] == 400
    status, closed = api.call("POST", path + "/status", {"status": "CLOSED"})
    assert status == 200 and closed["referralRouting"] == "UNRESOLVED"


def test_board_and_detail_scope_for_receiving_doctor(api, monkeypatch):
    vid = api.start_visit()
    path = f"/visits/{vid}"
    assert api.call("GET", path, who=MO)[0] == 403
    api.fill_required(vid)
    api.agents["risk"] = RiskClass.REFER_NOW
    assert api.call("POST", path + "/assess")[0] == 200
    saved = api.store.get_visit(vid)
    saved.complaint = Complaint(transcript="sensitive conversation")
    saved.outputs = Outputs(family_page_key="private-family.html")
    api.store.save_visit(saved)

    def no_links(_):
        pytest.fail("receiving routes must never generate family links")

    monkeypatch.setattr("saans.outputs.speech.output_urls", no_links)
    status, rows = api.call("GET", "/board", who=MO)
    assert status == 200 and len(rows) == 1
    row = rows[0]
    assert set(row) == {"visitId", "version", "ageMonths", "rules", "referral", "display"}
    assert row["rules"] == {"riskClass": "REFER_NOW"}
    assert set(row["referral"]) == {"status", "referredAt"}
    assert row["version"] == saved.version
    assert api.call("GET", path + "/events", who=MO)[0] == 403
    assert api.call("POST", path + "/assess", who=MO)[0] == 403
    for method, suffix, body in (
        ("GET", "", None),
        ("POST", "/received", {"expectedVersion": row["version"]}),
        ("POST", "/mo-review", {"diagnosis": "OTHER", "disposition": "ADMITTED", "note": "private note"}),
    ):
        status, detail = api.call(method, path + suffix, body, who=MO)
        assert status == 200 and detail["assessment"]["moNote"]
        assert detail["findings"]["spo2"]["value"] == 96
        assert not {"complaint", "outputs", "consentId", "trainingUse"}.intersection(detail)
    reviewed = api.call("GET", "/board", who=MO)[1][0]
    assert set(reviewed["moReview"]) == {"reviewedAt"}
    assert set(reviewed["referral"]) == {"status", "referredAt", "receivedAt"}
    anm = api.store.get_worker(ANM)
    anm.facility_id = api.ids["PHC facilityId"]
    api.store.put_worker(anm)
    assert api.call("GET", path, who=ANM)[0] == 403
