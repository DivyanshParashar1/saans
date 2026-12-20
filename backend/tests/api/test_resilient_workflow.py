"""Local HTTP regressions with real agents, protocol and DynamoDB tables under provider outages."""

from unittest.mock import Mock

import pytest

from saans.api import app
from saans.api.local import seed
from saans.chat import ToolCall
from saans.chat.fake import FakeChatClient, FakeTurn
from saans.llm.fake import FakeModelClient
from tests.api.conftest import MO, Api
from tests.api.test_talk_route import wav_b64

FITS = "danger_signs.convulsions"
PROVIDERS = {
    "stt": ("saans.stt.get_transcriber", "transcribe"),
    "chat": ("saans.chat.config.get_chat_client", "stream"),
    "model": ("saans.llm.factory.get_model_client", "generate"),
    "guard": ("saans.outputs.guardrail.from_env", "check"),
    "voice": ("saans.outputs.speech.from_env", "reply_mp3"),
    "family": ("saans.outputs.speech.family_from_env", "render"),
}


@pytest.fixture
def outage(store, monkeypatch):
    # Unlike the standard api fixture, keep the actual talk and assessment implementations.
    monkeypatch.setattr(app, "_store", store)
    monkeypatch.setenv("MEDGEMMA_ENDPOINT", "unreachable")
    monkeypatch.setenv("GUARDRAIL_ID", "unreachable")
    clients = {}
    for key, (factory, method) in PROVIDERS.items():
        client = Mock(provider="offline", model_id=key)
        getattr(client, method).side_effect = TimeoutError(key)
        monkeypatch.setattr(factory, Mock(return_value=client))
        clients[key] = client
    api = Api(store, seed(store))
    path = "/visits/" + api.start_visit("child Diya childId")
    return api, path, clients


def _answer(api, path, field, value):
    status, visit = api.call(
        "PATCH", path + "/findings", {"field": field, "value": value, "source": "WORKER_OBSERVED"}
    )
    assert status == 200, visit


def _partial_exam(api, path):
    api.fill_required(path.split("/")[-1])
    for field in (
        "chest_indrawing",
        "danger_signs.cannot_drink_or_feed",
        "danger_signs.vomits_everything",
        "danger_signs.lethargic_or_unconscious",
        "danger_signs.stridor_when_calm",
        "danger_signs.severe_malnutrition",
        "red_flags.gasping_or_irregular_breathing",
        "red_flags.cold_hands_and_feet",
        "red_flags.altered_sensorium",
        "red_flags.cyanosis",
    ):
        _answer(api, path, field, False)
    status, body = api.call("POST", path + "/assess", {})
    assert status == 400, body
    assert body["error"]["missing"] == [FITS]
    status, current = api.call("GET", path)
    assert status == 200 and "assessment" not in current and "referral" not in current
    assert "convulsions" not in current["findings"]["dangerSigns"]


@pytest.mark.parametrize("phase", ["request", "construction"])
def test_all_providers_offline_fail_loudly_and_keep_manual_exam_and_referral(outage, phase, monkeypatch):
    api, path, clients = outage
    if phase == "construction":
        for name, _ in PROVIDERS.values():
            monkeypatch.setattr(name, Mock(side_effect=ConnectionError(name)))
    version = api.call("GET", path)[1]["version"]

    status, greeting = api.call("POST", path + "/talk", {"language": "hi"})
    assert status == 503 and greeting["error"]["code"] == "CHAT_UNAVAILABLE"

    status, audio = api.call("POST", path + "/talk", {"audioBase64": wav_b64()})
    assert status == 200 and audio["heard"] is False and audio["error"] == "speech_unavailable"

    status, turn = api.call("POST", path + "/talk", {"text": "पता नहीं", "language": "hi"})
    assert status == 503 and turn["error"]["code"] == "CHAT_UNAVAILABLE"
    assert api.call("GET", path)[1]["version"] == version  # failed turns save nothing
    _partial_exam(api, path)
    clients["family"].render.assert_not_called()

    _answer(api, path, FITS, True)
    status, visit = api.call("POST", path + "/assess", {})
    assert status == 200, visit
    assert visit["rules"]["riskClass"] == "REFER_NOW"
    assert "R3_DANGER_SIGN" in {r["id"] for r in visit["rules"]["firedRules"]}
    slip = visit["assessment"]
    # No template text anywhere: the class is saved, the slip and the opinion say they failed and why.
    assert slip["slipStatus"] == "failed" and slip["slipError"] and not slip["fallbackUsed"]
    assert (
        slip["familyHi"] == [] and slip["careHi"] == [] and slip["moNote"] == "" == slip["nurseExplanation"]
    )
    assert slip["clinicalStatus"] == "failed" and slip["clinicalError"]
    assert "clinicalOpinion" not in slip and "outputs" not in visit
    if phase == "request":
        for key in ("stt", "chat", "model"):
            assert clients[key].method_calls, key

    status, board = api.call("GET", "/board", who=MO, query={"date": visit["visitDate"]})
    assert status == 200 and [v["visitId"] for v in board] == [visit["visitId"]]
    status, received = api.call("POST", path + "/received", {}, who=MO)
    assert status == 200 and received["referral"]["status"] == "RECEIVED"
    status, reviewed = api.call(
        "POST", path + "/mo-review", {"diagnosis": "SEVERE_PNEUMONIA", "disposition": "ADMITTED"}, who=MO
    )
    assert status == 200 and reviewed["referral"]["status"] == "ARRIVED"


def test_failed_slip_can_be_written_again_once_the_model_is_back(outage, monkeypatch):
    api, path, _ = outage
    _partial_exam(api, path)
    _answer(api, path, FITS, True)
    status, visit = api.call("POST", path + "/assess", {})
    assert status == 200 and visit["assessment"]["slipStatus"] == "failed"
    model = FakeModelClient()
    monkeypatch.setattr("saans.api.routes._slip_writer", lambda: model)
    monkeypatch.setattr(PROVIDERS["guard"][0], lambda: None)
    monkeypatch.setattr(PROVIDERS["family"][0], lambda: None)
    status, again = api.call("POST", path + "/slip", {})
    assert status == 200, again
    a = again["assessment"]
    assert a["slipStatus"] == "ok" and "slipError" not in a and a["familyHi"] and a["careHi"] and a["moNote"]
    assert again["rules"] == visit["rules"] and again["version"] > visit["version"]
    assert api.call("POST", path + "/slip", {})[1]["version"] == again["version"]  # nothing left to retry


def test_ambiguous_readback_during_outage_cannot_satisfy_required_sign(outage, monkeypatch):
    api, path, _ = outage
    chat = FakeChatClient(
        [
            FakeTurn(
                tool_calls=[ToolCall("n1", "note_finding", {"fact": FITS, "value": True, "quote": "झटके आए"})]
            )
        ]
    )
    with monkeypatch.context() as setup:
        setup.setattr(PROVIDERS["chat"][0], lambda: chat)
        status, offered = api.call("POST", path + "/talk", {"text": "झटके आए", "language": "hi"})
        assert status == 200 and offered["understood"][0]["status"] == "PENDING"
    status, answer = api.call(
        "POST", path + "/talk", {"text": "हाँ शायद नहीं", "heardEventId": offered["reply"]["eventId"]}
    )
    assert status == 503 and answer["error"]["code"] == "CHAT_UNAVAILABLE"
    _partial_exam(api, path)


def test_guardrail_startup_failure_fails_the_slip_before_any_text(outage, monkeypatch):
    api, path, _ = outage
    model = FakeModelClient()
    monkeypatch.setattr("saans.api.routes._slip_writer", lambda: model)
    monkeypatch.setattr(PROVIDERS["guard"][0], Mock(side_effect=ConnectionError("guardrail unavailable")))
    _partial_exam(api, path)
    _answer(api, path, FITS, True)
    status, visit = api.call("POST", path + "/assess", {})
    assert status == 200, visit
    assert not model.calls  # fail closed before generating unguarded text
    a = visit["assessment"]
    assert a["slipStatus"] == "failed" and "guardrail" in a["slipError"] and a["familyHi"] == []
    assert visit["rules"]["riskClass"] == "REFER_NOW"


def test_failed_retry_revokes_previous_artifacts_and_preserves_class(outage):
    from saans.models.visit import Outputs

    api, path, _ = outage
    _partial_exam(api, path)
    _answer(api, path, FITS, True)
    assert api.call("POST", path + "/assess", {})[0] == 200
    visit = api.store.get_visit(path.split("/")[-1])
    visit.outputs = Outputs(audio_key="stale.mp3", family_page_key="legacy.html")
    visit.assessment.slip_status = "ok"
    visit.assessment.fallback_used = True
    visit.assessment.mo_note = "old text"
    api.store.save_visit(visit)
    status, data = api.call("POST", path + "/slip", {"expectedVersion": visit.version})
    assert status == 200 and data["rules"]["riskClass"] == "REFER_NOW"
    assert "outputs" not in data
    saved = api.store.get_visit(visit.visit_id)
    assert saved.outputs is None and saved.assessment.slip_status == "failed"
    assert not saved.assessment.mo_note and not saved.assessment.family_hi
