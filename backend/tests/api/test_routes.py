from saans.models.enums import RiskClass

ANM = "dev-anm-sunita"
MO = "dev-mo-mehta"


def test_me_and_facility(api):
    status, body = api.call("GET", "/me")
    assert status == 200
    assert body["worker"]["name"] == "Sunita" and body["facility"]["type"] == "SUB_CENTRE"
    status, fac = api.call("GET", f"/facilities/{api.ids['PHC facilityId']}")
    assert status == 200 and fac["type"] == "PHC"


def test_auth_failures(api):
    assert api.call("GET", "/me", who=None)[0] == 403
    assert api.call("GET", "/me", who="nobody")[0] == 403


def test_unknown_route_and_method(api):
    assert api.call("GET", "/nope")[0] == 404
    assert api.call("DELETE", "/me")[0] == 405


def test_find_child_register_and_history(api):
    status, found = api.call("GET", "/children", query={"phone": "98333 33333"})
    assert status == 200 and len(found[0]["children"]) == 2
    assert api.call("GET", "/children")[0] == 400

    status, cg = api.call(
        "POST",
        "/caregivers",
        {"phone": "9844444444", "name": "Meena", "place": {"district": "Sitapur", "state": "UP"}},
    )
    assert status == 201 and cg["registeredByWorkerId"] == ANM
    status, child = api.call(
        "POST",
        "/children",
        {"caregiverId": cg["caregiverId"], "name": "Raju", "sex": "M", "dateOfBirth": "2025-01-10"},
    )
    assert status == 201
    assert api.call("GET", f"/children/{child['childId']}")[1]["name"] == "Raju"
    assert api.call("GET", f"/children/{child['childId']}/visits")[1] == []
    assert api.call("GET", "/children/nope")[0] == 404
    assert api.call("GET", f"/children/{child['childId']}/visits", query={"limit": "x"})[0] == 400

    status, _ = api.call(
        "POST", "/children", {"caregiverId": "missing", "name": "A", "sex": "M", "dateOfBirth": "2025-01-10"}
    )
    assert status == 404
    assert api.call("POST", "/children", {"name": "A"})[0] == 400


def test_consent(api):
    cid = api.ids["caregiverId"]
    status, c = api.call(
        "POST",
        "/consents",
        {
            "caregiverId": cid,
            "childIds": [api.ids["child Aarav childId"]],
            "scopes": {"careRecord": True},
            "version": "v2",
            "method": "SIGNATURE",
        },
    )
    assert status == 201 and c["witnessWorkerId"] == ANM
    assert api.store.get_caregiver(cid).active_consent_id == c["consentId"]
    assert api.call("POST", "/consents", {"caregiverId": cid})[0] == 400


def test_start_visit_and_read(api):
    vid = api.start_visit()
    status, v = api.call("GET", f"/visits/{vid}")
    assert status == 200 and v["status"] == "INTAKE" and v["trainingUse"] is True
    status, events = api.call("GET", f"/visits/{vid}/events")
    assert status == 200 and events[0]["type"] == "STATUS"
    assert api.call("GET", f"/visits/{vid}/events", query={"type": "TURN"})[1] == []
    assert api.call("GET", f"/visits/{vid}/events", query={"type": "WAT"})[0] == 400
    assert api.call("GET", "/visits/nope")[0] == 404
    assert api.call("POST", "/visits", {})[0] == 400
    assert api.call("POST", "/visits", {"childId": "nope"})[0] == 404
    status, kids = api.call("GET", f"/children/{api.ids['child Aarav childId']}/visits")
    assert [x["visitId"] for x in kids] == [vid]


def test_intake_flow_and_suggestions(api):
    vid = api.start_visit()
    status, out = api.call("POST", f"/visits/{vid}/intake")
    assert status == 200 and out["questionHi"] and out["targetFact"] == "temp_c" and not out["done"]
    assert out["visit"]["intake"]["turns"] == 1 and "temp_c" in out["visit"]["intake"]["askedFacts"]

    status, out = api.call("POST", f"/visits/{vid}/intake", {"text": "teen din se khansi"})
    assert status == 200 and len(out["suggestions"]) == 2
    assert out["visit"]["complaint"]["transcript"] == "teen din se khansi"
    status, out2 = api.call("POST", f"/visits/{vid}/intake", {"text": "jhatke aaye"})
    assert out2["visit"]["complaint"]["transcript"] == "teen din se khansi\njhatke aaye"
    assert api.call("POST", f"/visits/{vid}/intake", {"text": ""})[0] == 400

    cough, convulsions = out["suggestions"]
    status, v = api.call("POST", f"/visits/{vid}/suggestions/{cough['eventId']}", {"decision": "CONFIRMED"})
    assert status == 200
    assert v["findings"]["coughDays"]["value"] == 3
    assert v["findings"]["coughDays"]["source"] == "AGENT_SUGGESTED_CONFIRMED"
    status, v = api.call(
        "POST", f"/visits/{vid}/suggestions/{convulsions['eventId']}", {"decision": "CONFIRMED"}
    )
    assert v["findings"]["dangerSigns"]["convulsions"]["value"] is True
    assert "danger_signs.convulsions" not in v["intake"]["missingFacts"]
    edits = api.call("GET", f"/visits/{vid}/events", query={"type": "EDIT"})[1]
    assert {e["field"] for e in edits} == {"cough_days", "danger_signs.convulsions"}
    sug = api.call("GET", f"/visits/{vid}/events", query={"type": "SUGGESTION"})[1]
    assert {s["status"] for s in sug if s["eventId"] in (cough["eventId"], convulsions["eventId"])} == {
        "CONFIRMED"
    }

    dismissed = out2["suggestions"][0]
    status, v = api.call(
        "POST", f"/visits/{vid}/suggestions/{dismissed['eventId']}", {"decision": "DISMISSED"}
    )
    assert status == 200
    assert api.call("POST", f"/visits/{vid}/suggestions/nope", {"decision": "CONFIRMED"})[0] == 404
    assert api.call("POST", f"/visits/{vid}/suggestions/{cough['eventId']}", {"decision": "MAYBE"})[0] == 400


def test_intake_done_moves_to_exam(api):
    vid = api.start_visit()
    api.agents["done"] = True
    status, out = api.call("POST", f"/visits/{vid}/intake", {"text": "khansi"})
    assert out["done"] is True and out["visit"]["status"] == "EXAM"
    assert api.call("POST", f"/visits/{vid}/intake")[0] == 400  # intake is over


def test_patch_findings(api):
    vid = api.start_visit()

    def patch(field, value, source="MANUAL"):
        return api.call(
            "PATCH", f"/visits/{vid}/findings", {"field": field, "value": value, "source": source}
        )

    status, v = patch("breathRate", 55, "COUNTED")
    assert status == 200 and v["findings"]["breathRate"] == {
        "value": 55,
        "source": "COUNTED",
        "by": ANM,
        "at": v["findings"]["breathRate"]["at"],
    }
    assert (
        patch("dangerSigns.convulsions", False)[1]["findings"]["dangerSigns"]["convulsions"]["value"] is False
    )
    assert patch("chestIndrawing", True)[1]["findings"]["chestIndrawing"]["value"] is True
    edits = api.call("GET", f"/visits/{vid}/events", query={"type": "EDIT"})[1]
    assert {e["field"] for e in edits} == {"breath_rate", "danger_signs.convulsions", "chest_indrawing"}
    assert patch("breathRate", 60)[1]["findings"]["breathRate"]["value"] == 60

    assert patch("breathRate", "fast")[0] == 400
    assert patch("breathRate", True)[0] == 400
    assert patch("breathRate", 50.5)[0] == 400
    assert patch("chestIndrawing", 1)[0] == 400
    assert patch("tempC", -1)[0] == 400
    assert patch("favouriteColour", 1)[0] == 400
    assert patch("dangerSigns.sneezing", True)[0] == 400
    assert patch("breathRate", 50, "TELEPATHY")[0] == 400
    assert api.call("PATCH", f"/visits/{vid}/findings", {"field": "spo2", "source": "MANUAL"})[0] == 400
    assert (
        api.call("PATCH", "/visits/nope/findings", {"field": "spo2", "value": 90, "source": "MANUAL"})[0]
        == 404
    )


def test_assess_refer_creates_referral(api):
    vid = api.start_visit()
    api.fill_required(vid)
    api.agents["risk"] = RiskClass.REFER_NOW
    status, v = api.call("POST", f"/visits/{vid}/assess")
    assert status == 200 and v["status"] == "ASSESSED"
    assert v["rules"]["riskClass"] == "REFER_NOW" and v["assessment"]["modelId"] == "fake"
    assert v["referral"]["toFacilityId"] == api.ids["PHC facilityId"]
    assert "followUp" not in v
    runs = api.call("GET", f"/visits/{vid}/events", query={"type": "AGENT_RUN"})[1]
    assert runs[0]["agent"] == "ASSESSMENT" and runs[0]["latencyMs"] == 12


def test_assess_treat_plans_follow_up(api):
    vid = api.start_visit()
    api.fill_required(vid)
    status, v = api.call("POST", f"/visits/{vid}/assess")
    assert status == 200 and "referral" not in v and v["followUp"]["dueDate"]


def test_assess_missing_findings_is_400(api):
    vid = api.start_visit()
    api.agents["assess_error"] = ["weight_kg", "danger_signs.cannot_drink_or_feed"]
    status, body = api.call("POST", f"/visits/{vid}/assess")
    assert status == 400 and "weight_kg" in body["error"]["message"]
    assert body["error"]["missing"] == ["weight_kg", "danger_signs.cannot_drink_or_feed"]


def test_status(api):
    vid = api.start_visit()
    status, v = api.call("POST", f"/visits/{vid}/status", {"status": "EXAM"})
    assert status == 200 and v["status"] == "EXAM"
    assert api.call("POST", f"/visits/{vid}/status", {"status": "BOGUS"})[0] == 400


def test_mo_flow(api):
    vid = api.start_visit()
    api.fill_required(vid)
    api.agents["risk"] = RiskClass.REFER_URGENT
    api.call("POST", f"/visits/{vid}/assess")

    assert api.call("GET", "/board", who=ANM)[0] == 403
    assert api.call("POST", f"/visits/{vid}/received", who=ANM)[0] == 403
    assert api.call("POST", f"/visits/{vid}/mo-review", {}, who=ANM)[0] == 403

    status, board = api.call("GET", "/board", who=MO)
    assert status == 200 and [x["visitId"] for x in board] == [vid]
    assert api.call("GET", "/board", who=MO, query={"date": "2020-01-01"})[1] == []
    assert api.call("GET", "/board", who=MO, query={"date": "garbage"})[0] == 400

    status, v = api.call("POST", f"/visits/{vid}/received", who=MO)
    assert status == 200 and v["referral"]["status"] == "RECEIVED"
    assert (
        api.call(
            "POST", f"/visits/{vid}/mo-review", {"diagnosis": "NOPE", "disposition": "ADMITTED"}, who=MO
        )[0]
        == 400
    )
    status, v = api.call(
        "POST",
        f"/visits/{vid}/mo-review",
        {"diagnosis": "SEVERE_PNEUMONIA", "disposition": "ADMITTED", "note": "oxygen"},
        who=MO,
    )
    assert status == 200 and v["moReview"]["moWorkerId"] == MO and v["referral"]["status"] == "ARRIVED"
    assert api.call("POST", "/visits/nope/received", who=MO)[0] == 404


def test_received_without_referral_is_400(api):
    vid = api.start_visit()
    assert api.call("POST", f"/visits/{vid}/received", who=MO)[0] == 400


def test_follow_ups(api):
    vid = api.start_visit()
    api.fill_required(vid)
    api.call("POST", f"/visits/{vid}/assess")  # TREAT -> follow-up in 2 days
    assert api.call("GET", "/follow-ups")[1] == []
    status, due = api.call("GET", "/follow-ups", query={"date": "2099-01-01"})
    assert status == 200 and [x["visitId"] for x in due] == [vid]
    assert api.call("POST", f"/visits/{vid}/follow-up", {"outcome": "SOMETIMES"})[0] == 400
    status, v = api.call("POST", f"/visits/{vid}/follow-up", {"outcome": "BETTER"})
    assert status == 200 and v["followUp"]["outcome"] == "BETTER"
    assert api.call("GET", "/follow-ups", query={"date": "2099-01-01"})[1] == []


def test_follow_up_without_plan_is_400(api):
    vid = api.start_visit()
    assert api.call("POST", f"/visits/{vid}/follow-up", {"outcome": "BETTER"})[0] == 400


def test_conflict_is_409(api, monkeypatch):
    from saans.db.repo import Conflict, Store

    vid = api.start_visit()

    def boom(self, v):
        raise Conflict("changed")

    monkeypatch.setattr(Store, "save_visit", boom)
    status, body = api.call(
        "PATCH", f"/visits/{vid}/findings", {"field": "spo2", "value": 90, "source": "MANUAL"}
    )
    assert status == 409 and body["error"]["code"] == "CONFLICT"


def test_bad_json_body(api):
    from saans.api import app

    out = app.handler(
        {
            "rawPath": "/visits",
            "requestContext": {"http": {"method": "POST"}, "authorizer": {"jwt": {"claims": {"sub": ANM}}}},
            "body": "{not json",
        }
    )
    assert out["statusCode"] == 400
