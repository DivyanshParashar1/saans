import re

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
    assert re.fullmatch(r"visits/V1/[a-f0-9]{32}/family\.mp3", out.audio_key)
    assert out.family_page_key == out.audio_key.removesuffix(".mp3") + ".html"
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


def test_question_audio_is_synthesized_once_and_cached(aws, monkeypatch):
    speech = PollySpeech("out")
    calls = []
    real = speech.synthesize
    monkeypatch.setattr(speech, "synthesize", lambda lines: calls.append(lines) or real(lines))
    url1 = speech.question_url("क्या बच्चे को झटके आए?")
    url2 = speech.question_url("क्या बच्चे को झटके आए?")
    url3 = speech.question_url("क्या बच्चा दूध पी पा रहा है?")
    assert len(calls) == 2  # the repeated question came from the cache
    assert "/tts/Kajal/" in url1 and ("X-Amz-Expires=3600" in url1 or "Expires=" in url1)
    assert url1.split("?")[0] == url2.split("?")[0] != url3.split("?")[0]
    keys = [o["Key"] for o in boto3.client("s3").list_objects_v2(Bucket="out")["Contents"]]
    assert sum(k.startswith("tts/Kajal/") for k in keys) == 2


def test_polly_failure_fails_the_family_page(aws, monkeypatch):
    from saans.agents.assessment import default_deps

    monkeypatch.setenv("OUTPUT_BUCKET", "out")
    monkeypatch.setenv("GNANI_API_KEY", "test-key")
    monkeypatch.delenv("GUARDRAIL_ID", raising=False)
    assert isinstance(speech_from_env(), PollySpeech)
    renderer = default_deps()["speech"]
    assert isinstance(renderer, PollySpeech)

    def unavailable(lines):
        raise TimeoutError("unavailable")

    monkeypatch.setattr(renderer, "synthesize", unavailable)
    with pytest.raises(TimeoutError):  # no text-only page is published in place of the real one
        renderer.render("V3", ["हिन्दी"], ["देखभाल"])
    assert "Contents" not in boto3.client("s3").list_objects_v2(Bucket="out", Prefix="visits/V3/")


@pytest.mark.parametrize("response", [{}, {"action": "UNKNOWN"}])
def test_malformed_guardrail_response_is_never_a_pass(response):
    with pytest.raises(ValueError):
        BedrockGuardrail("gid", client=StubBedrock(response)).check(["example"])


def test_audio_upload_failure_fails_the_family_page(aws, monkeypatch):
    speech = PollySpeech("out")
    put = speech._s3.put_object

    def upload(**kwargs):
        if kwargs["Key"].endswith(".mp3"):
            raise TimeoutError
        return put(**kwargs)

    monkeypatch.setattr(speech._s3, "put_object", upload)
    with pytest.raises(TimeoutError):
        speech.render("V4", ["परीक्षण"], [])
