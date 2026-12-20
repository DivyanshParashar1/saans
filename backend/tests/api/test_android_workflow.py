"""Diya's Android HTTP workflow through the real Lambda handler, agents, rules and moto tables."""

import json

from saans.api import app
from saans.api.local import seed
from saans.chat import ToolCall
from saans.chat.fake import FakeChatClient, FakeTurn
from saans.llm.fake import FakeModelClient


def test_android_diya_referral_from_hindi_intake_to_phc_review(store, monkeypatch):
    ids = seed(store)
    nurse, doctor = ids["ANM (Sunita) workerId"], ids["MO (Mehta) workerId"]
    monkeypatch.setattr(app, "_store", store)
    for key in ("GNANI_API_KEY", "OUTPUT_BUCKET", "GUARDRAIL_ID", "MEDGEMMA_ENDPOINT"):
        monkeypatch.delenv(key, raising=False)
    sign = "danger_signs.convulsions"
    chat = FakeChatClient(
        [
            FakeTurn("नमस्ते। दिया को क्या परेशानी है?"),
            FakeTurn(
                tool_calls=[ToolCall("n1", "note_finding", {"fact": sign, "value": True, "quote": "झटके आए"})]
            ),
            FakeTurn("क्या दिया को झटके आए थे?"),
        ]
    )
    model = FakeModelClient()
    monkeypatch.setattr("saans.chat.config.get_chat_client", lambda: chat)
    monkeypatch.setattr("saans.api.routes._slip_writer", lambda: model)

    def call(method, path, body=None, *, who=nurse, query=None, expected=200):
        response = app.handler(
            {
                "rawPath": path,
                "requestContext": {
                    "http": {"method": method},
                    "authorizer": {"jwt": {"claims": {"sub": who}}},
                },
                "queryStringParameters": query,
                "body": json.dumps(body) if body is not None else None,
            }
        )
        data = json.loads(response["body"])
        assert response["statusCode"] == expected, (method, path, data)
        return data

    assert call("GET", "/me")["worker"]["role"] == "ANM"
    families = call("GET", "/children", query={"phone": "9833333333"})
    child_id = next(c["childId"] for c in families[0]["children"] if c["name"] == "Diya")
    visit = call("POST", "/visits", {"childId": child_id}, expected=201)
    assert visit["ageMonths"] == 8
    path = "/visits/" + visit["visitId"]

    def update(endpoint, body, *, who=nurse, expected=200):
        method = "PATCH" if endpoint == "findings" else "POST"
        return call(
            method,
            path + "/" + endpoint,
            {**body, "expectedVersion": visit["version"]},
            who=who,
            expected=expected,
        )

    native = {"language": "hi", "replyAudio": False}
    greeting = update("talk", native)
    assert greeting["language"] == "hi" and greeting["replyAudioBase64"] is None
    visit = greeting["visit"]
    words = "चार दिन से खाँसी है और कल रात झटके आए"
    turn = update("talk", {**native, "text": words})
    visit = turn["visit"]
    assert visit["complaint"]["transcript"] == words
    chip = next(f for f in turn["understood"] if f["fact"] == sign)
    assert chip["status"] == "PENDING" and "convulsions" not in visit["findings"]["dangerSigns"]
    visit = update("suggestions/" + chip["eventId"], {"decision": "CONFIRMED"})
    assert visit["findings"]["dangerSigns"]["convulsions"]["value"] is True

    # The phone syncs each explicitly saved answer with the last acknowledged visit version.
    visit = call("GET", path)
    for field, value, source in [
        ("breath_rate", 56, "COUNTED"),
        ("temp_c", 38.4, "MANUAL"),
        ("weight_kg", 7.4, "MANUAL"),
        ("cough_days", 4, "CAREGIVER_ANSWER"),
        ("chest_indrawing", False, "WORKER_OBSERVED"),
        ("danger_signs.cannot_drink_or_feed", False, "CAREGIVER_ANSWER"),
        ("danger_signs.vomits_everything", False, "CAREGIVER_ANSWER"),
        ("danger_signs.lethargic_or_unconscious", False, "WORKER_OBSERVED"),
        ("danger_signs.stridor_when_calm", False, "WORKER_OBSERVED"),
        ("danger_signs.severe_malnutrition", False, "WORKER_OBSERVED"),
        ("red_flags.gasping_or_irregular_breathing", False, "WORKER_OBSERVED"),
        ("red_flags.cold_hands_and_feet", False, "WORKER_OBSERVED"),
        ("red_flags.altered_sensorium", False, "WORKER_OBSERVED"),
        ("red_flags.cyanosis", False, "WORKER_OBSERVED"),
    ]:
        visit = update("findings", {"field": field, "value": value, "source": source})

    error = update("assess", {}, expected=400)
    assert error["error"]["missing"] == ["spo2"] and not model.calls
    assert call("GET", "/board", who=doctor, query={"date": visit["visitDate"]}) == []
    visit = update("findings", {"field": "spo2", "value": 93, "source": "MANUAL"})
    visit = update("assess", {})
    assert visit["rules"]["riskClass"] == "REFER_NOW"
    findings = visit["findings"]
    assert findings["dangerSigns"]["convulsions"]["source"] == "AGENT_SUGGESTED_CONFIRMED"
    assert findings["breathRate"]["source"] == "COUNTED"
    assert findings["spo2"]["source"] == "MANUAL"
    assert {"R3_DANGER_SIGN", "R6_FAST_BREATHING"} <= {r["id"] for r in visit["rules"]["firedRules"]}
    assert model.calls and visit["assessment"]["familyHi"] and visit["assessment"]["careHi"]
    assert visit["referral"]["toFacilityId"] == ids["PHC facilityId"]
    visit = update("status", {"status": "CLOSED"})
    history = call("GET", f"/children/{child_id}/visits", query={"limit": "5"})
    assert history[0]["visitId"] == visit["visitId"] and history[0]["status"] == "CLOSED"
    assert call("GET", f"/children/{child_id}")["historySummary"]["lastClass"] == "REFER_NOW"

    assert call("GET", "/me", who=doctor)["worker"]["role"] == "MO"
    board = call("GET", "/board", who=doctor, query={"date": visit["visitDate"]})
    assert [v["visitId"] for v in board] == [visit["visitId"]]
    visit = board[0]
    assert visit["display"]["childName"] == "Diya" and visit["referral"]["status"] == "SENT"
    assert visit["referral"]["referredAt"]
    assert "assessment" not in visit and "findings" not in visit
    visit = call("GET", path, who=doctor)
    assert visit["assessment"]["moNote"] and visit["findings"]["spo2"]["value"] == 93
    assert "complaint" not in visit and "outputs" not in visit
    district = call("GET", "/analytics/district", who=doctor)
    assert district["visits"] == district["referrals"] == district["pending"] == 1
    assert district["previousReferrals"] == 0
    visit = update("received", {}, who=doctor)
    assert visit["referral"]["status"] == "RECEIVED"
    district = call("GET", "/analytics/district", who=doctor)
    assert district["pending"] == 0 and district["arrived"] == 1
    visit = update("mo-review", {"diagnosis": "SEVERE_PNEUMONIA", "disposition": "ADMITTED"}, who=doctor)
    assert visit["referral"]["status"] == "ARRIVED" and visit["moReview"]["moWorkerId"] == doctor
    summary = call("GET", f"/children/{child_id}")["historySummary"]
    assert summary["visitCount"] == 1 and summary["admissions"] == 1
    assert summary["lastDiagnosis"] == "SEVERE_PNEUMONIA"
