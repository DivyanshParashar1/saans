from datetime import timedelta

import boto3
import pytest
from botocore.config import Config
from moto import mock_aws

from saans.ids import utcnow
from saans.models.enums import RiskClass
from saans.models.visit import Complaint, Outputs
from saans.outputs.speech import output_urls
from tests.api.conftest import ANM, MO


def _referred_visit(api):
    vid = api.start_visit()
    api.fill_required(vid)
    api.agents["risk"] = RiskClass.REFER_URGENT
    assert api.call("POST", f"/visits/{vid}/assess")[0] == 200
    return vid


def test_get_caregiver(api):
    cid = api.ids["caregiverId"]
    for who in (ANM, MO):
        status, c = api.call("GET", f"/caregivers/{cid}", who=who)
        assert status == 200
        assert c["name"] == "Kavita" and c["nameHi"] == "कविता" and c["phone"] == "+919833333333"
        assert c["relation"] == "MOTHER" and c["place"]["district"] == "Sitapur"
    assert api.call("GET", "/caregivers/nope")[0] == 404
    assert api.call("GET", f"/caregivers/{cid}", who=None)[0] == 403


def test_board_and_visit_carry_display_names(api):
    vid = _referred_visit(api)
    status, board = api.call("GET", "/board", who=MO)
    assert status == 200
    assert board[0]["display"] == {
        "childName": "Aarav",
        "childNameHi": "आरव",
        "fromFacilityName": "Rampur Sub-Centre",
    }
    status, v = api.call("GET", f"/visits/{vid}")
    assert v["display"]["workerNameHi"] == "सुनीता" and v["display"]["toFacilityName"] == "Sadar PHC"
    # Not stored: the raw item has no display.
    assert not hasattr(api.store.get_visit(vid), "display")
    status, v = api.call("POST", f"/visits/{vid}/received", who=MO)
    assert v["display"]["childName"] == "Aarav"


def test_mo_has_hindi_name(api):
    assert api.store.get_worker(MO).name_hi == "मेहता"


def test_follow_up_summaries_and_outcomes_exclude_private_visit_data(api, monkeypatch):
    api.agents["risk"] = RiskClass.TREAT
    vid = api.start_visit()
    api.fill_required(vid)
    api.call("POST", f"/visits/{vid}/assess")
    visit = api.store.get_visit(vid)
    visit.complaint = Complaint(transcript="private conversation")
    visit.outputs = Outputs(family_page_key="private-family.html")
    api.store.save_visit(visit)

    def no_links(_):
        pytest.fail("follow-up routes must not sign family links")

    monkeypatch.setattr("saans.outputs.speech.output_urls", no_links)
    date = visit.follow_up.due_date.isoformat()
    status, due = api.call("GET", "/follow-ups", query={"date": date})
    assert status == 200 and due == [
        {
            "visitId": vid,
            "version": visit.version,
            "ageMonths": visit.age_months,
            "visitDate": visit.visit_date.isoformat(),
            "rules": {"riskClass": "TREAT"},
            "display": {"childName": "Aarav", "childNameHi": "आरव", "fromFacilityName": "Rampur Sub-Centre"},
            "followUp": {"dueDate": date},
        }
    ]
    status, saved = api.call(
        "POST", f"/visits/{vid}/follow-up", {"outcome": "BETTER", "expectedVersion": due[0]["version"]}
    )
    assert status == 200 and set(saved) == {"visitId", "version", "followUp"}
    assert saved["visitId"] == vid and saved["version"] == visit.version + 1
    assert set(saved["followUp"]) == {"dueDate", "doneAt", "outcome"}
    assert saved["followUp"]["dueDate"] == date and saved["followUp"]["outcome"] == "BETTER"
    assert saved["followUp"]["doneAt"]


@mock_aws
def test_output_urls_are_presigned_https_and_capped(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("OUTPUT_BUCKET", "out")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-2")
    s3 = boto3.client("s3", region_name="ap-southeast-2", config=Config(signature_version="s3v4"))
    outputs = Outputs(
        audio_key="visits/v1/family.mp3",
        family_page_key="visits/v1/family.html",
        qr_expires_at=utcnow() + timedelta(days=7),
    )
    urls = output_urls(outputs, s3=s3)
    assert urls["familyPageUrl"].startswith("https://") and "visits/v1/family.html" in urls["familyPageUrl"]
    assert "visits/v1/family.mp3" in urls["audioUrl"]
    assert "X-Amz-Expires=" in urls["familyPageUrl"]
    short = Outputs(family_page_key="k.html", qr_expires_at=utcnow() + timedelta(hours=1))
    assert "X-Amz-Expires=3" in output_urls(short, s3=s3)["familyPageUrl"]  # about 3600 s
    assert output_urls(Outputs(family_page_key="k", qr_expires_at=utcnow() - timedelta(days=1)), s3=s3) == {}
    monkeypatch.delenv("OUTPUT_BUCKET")
    assert output_urls(outputs, s3=s3) == {}


def test_visit_outputs_get_urls_when_bucket_set(api, monkeypatch):
    vid = api.start_visit()
    assert api.call("POST", f"/visits/{vid}/assess", {})[0] == 200
    visit = api.store.get_visit(vid)
    visit.outputs = Outputs(family_page_key="visits/x/family.html", audio_key="visits/x/family.mp3")
    api.store.save_visit(visit)
    monkeypatch.setenv("OUTPUT_BUCKET", "out")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-2")
    status, v = api.call("GET", f"/visits/{vid}")
    assert v["outputs"]["familyPageUrl"].startswith("https://")
    assert v["outputs"]["audioUrl"].startswith("https://")
    monkeypatch.delenv("OUTPUT_BUCKET")
    assert "familyPageUrl" not in api.call("GET", f"/visits/{vid}")[1]["outputs"]


@pytest.mark.parametrize(
    "legacy", ["fallback", "unknown_status", "no_writer", "guardrail_missing", "blocked"]
)
def test_unverified_slip_is_hidden_from_nurse_history_and_doctor(api, monkeypatch, legacy):
    from saans.models.visit import GuardrailResult

    vid = _referred_visit(api)
    visit = api.store.get_visit(vid)
    a = visit.assessment
    a.guardrail = GuardrailResult(action="NONE")
    if legacy == "fallback":
        a.fallback_used = True
    elif legacy == "unknown_status":
        a.slip_status = ""
    elif legacy == "no_writer":
        a.writer_model_id = None
    elif legacy == "guardrail_missing":
        a.guardrail = None
    else:
        a.guardrail = GuardrailResult(action="GUARDRAIL_INTERVENED")
    visit.outputs = Outputs(family_page_key="old.html", audio_key="old.mp3")
    api.store.save_visit(visit)
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "test-api")
    monkeypatch.setattr("saans.outputs.speech.output_urls", lambda *_: pytest.fail("signed stale links"))
    for who in [ANM, MO]:
        code, data = api.call("GET", f"/visits/{vid}", who=who)
        assert code == 200 and "outputs" not in data
        assert data["rules"]["riskClass"] == "REFER_URGENT"
        assert data["assessment"]["slipStatus"] == "failed"
        assert not any(data["assessment"][k] for k in ("moNote", "nurseExplanation", "familyHi", "careHi"))
    code, rows = api.call("GET", f"/children/{visit.child_id}/visits")
    assert code == 200 and "outputs" not in rows[0] and not rows[0]["assessment"]["familyHi"]
    assert api.store.get_visit(vid).assessment.mo_note == a.mo_note
