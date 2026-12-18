from datetime import timedelta

import boto3
from botocore.config import Config
from moto import mock_aws

from saans.ids import utcnow
from saans.models.enums import RiskClass
from saans.models.visit import Outputs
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
        "workerName": "Sunita",
        "workerNameHi": "सुनीता",
        "workerTitle": "SISTER",
        "fromFacilityName": "Rampur Sub-Centre",
        "toFacilityName": "Sadar PHC",
    }
    status, v = api.call("GET", f"/visits/{vid}")
    assert v["display"]["workerNameHi"] == "सुनीता" and v["display"]["toFacilityName"] == "Sadar PHC"
    # Not stored: the raw item has no display.
    assert not hasattr(api.store.get_visit(vid), "display")
    status, v = api.call("POST", f"/visits/{vid}/received", who=MO)
    assert v["display"]["childName"] == "Aarav"


def test_mo_has_hindi_name(api):
    assert api.store.get_worker(MO).name_hi == "मेहता"


def test_follow_ups_carry_display(api):
    api.agents["risk"] = RiskClass.TREAT
    vid = api.start_visit()
    api.fill_required(vid)
    api.call("POST", f"/visits/{vid}/assess")
    status, due = api.call("GET", "/follow-ups", query={"date": "2099-01-01"})
    assert status == 200 and due and due[0]["display"]["childName"] == "Aarav"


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
