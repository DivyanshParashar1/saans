import boto3
import pytest
from moto import mock_aws

from saans.outputs.guardrail import BedrockGuardrail
from saans.outputs.guardrail import from_env as guardrail_from_env
from saans.outputs.speech import PollySpeech
from saans.outputs.speech import from_env as speech_from_env


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")
    with mock_aws():
        boto3.client("s3", region_name="ap-southeast-2").create_bucket(
            Bucket="out", CreateBucketConfiguration={"LocationConstraint": "ap-southeast-2"}
        )
        yield


def test_speech_writes_audio_and_page(aws):
    out = PollySpeech("out").render("V1", ["बच्चे को अस्पताल ले जाइए।"], ["बच्चे को गरम रखिए।"])
    assert out.audio_key == "visits/V1/family.mp3" and out.family_page_key == "visits/V1/family.html"
    s3 = boto3.client("s3", region_name="ap-southeast-2")
    page = s3.get_object(Bucket="out", Key=out.family_page_key)["Body"].read().decode()
    assert "बच्चे को अस्पताल ले जाइए।" in page and "<audio" in page and 'lang="hi"' in page
    assert s3.head_object(Bucket="out", Key=out.audio_key)["ContentType"] == "audio/mpeg"
    assert (out.qr_expires_at - __import__("saans.ids", fromlist=["utcnow"]).utcnow()).days in (6, 7)


def test_speech_page_escapes_html(aws):
    out = PollySpeech("out").render("V2", ["<script>x</script>"], [])
    page = boto3.client("s3", region_name="ap-southeast-2").get_object(Bucket="out", Key=out.family_page_key)
    assert b"<script>x" not in page["Body"].read()


class StubBedrock:
    def __init__(self, resp):
        self.resp, self.kw = resp, None

    def apply_guardrail(self, **kw):
        self.kw = kw
        return self.resp


def test_guardrail_pass_and_intervene():
    ok = BedrockGuardrail("gid", "1", client=StubBedrock({"action": "NONE", "assessments": []}))
    r = ok.check(["a", "b"])
    assert not r.intervened and r.to_result().action == "NONE"
    assert ok._client.kw["source"] == "OUTPUT" and len(ok._client.kw["content"]) == 2
    bad = BedrockGuardrail(
        "gid",
        client=StubBedrock(
            {"action": "GUARDRAIL_INTERVENED", "assessments": [{"topicPolicy": {"topics": [1]}}]}
        ),
    )
    r = bad.check(["x"])
    assert r.intervened and r.blocked == ["topicPolicy"] and r.to_result().action == "GUARDRAIL_INTERVENED"


def test_from_env(monkeypatch):
    monkeypatch.delenv("GUARDRAIL_ID", raising=False)
    monkeypatch.delenv("OUTPUT_BUCKET", raising=False)
    assert guardrail_from_env() is None and speech_from_env() is None
