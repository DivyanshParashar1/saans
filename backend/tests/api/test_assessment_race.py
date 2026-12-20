"""Interleave two real /assess requests at the voice call using local DynamoDB and S3."""

import base64
import html

import boto3

from saans.api import app
from saans.api.local import seed
from saans.llm.fake import FakeModelClient
from saans.models.enums import AgentName, EventType
from saans.outputs.speech import PollySpeech
from tests.agents.agent_helpers import make_findings
from tests.api.conftest import Api


def test_losing_assessment_cannot_overwrite_saved_qr_or_audio(store, monkeypatch):
    bucket = "family-outputs"
    region = "ap-southeast-2"
    s3 = boto3.client("s3", region_name=region)
    s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": region})
    monkeypatch.setenv("OUTPUT_BUCKET", bucket)
    for name in ("GUARDRAIL_ID", "MEDGEMMA_ENDPOINT", "GNANI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("saans.api.routes._slip_writer", FakeModelClient)
    monkeypatch.setattr(app, "_store", store)
    api = Api(store, seed(store))
    visit_id = api.start_visit("child Diya childId")
    visit = store.get_visit(visit_id)
    visit.findings = make_findings()
    store.save_visit(visit)
    path = "/visits/" + visit_id
    attempts = []
    competing = []

    def synthesize(self, lines):
        audio = "\n".join(lines).encode()
        attempts.append(audio)
        if len(attempts) == 1:
            # While A is waiting on Polly, B saves a corrected finding and wins the assessment.
            competing.append(
                api.call(
                    "PATCH",
                    path + "/findings",
                    {
                        "field": "danger_signs.convulsions",
                        "value": True,
                        "source": "WORKER_OBSERVED",
                    },
                )
            )
            competing.append(api.call("POST", path + "/assess", {}))
        return audio

    monkeypatch.setattr(PollySpeech, "synthesize", synthesize)
    status, _ = api.call("POST", path + "/assess", {"expectedVersion": visit.version})
    assert status == 409
    assert [code for code, _ in competing] == [200, 200]
    assert len(attempts) == 2 and attempts[0] != attempts[1]
    winner = competing[1][1]
    assert winner["rules"]["riskClass"] == "REFER_NOW"

    # A fresh read and repeated assessment must keep B's private object keys.
    for method, suffix in (("GET", ""), ("POST", "/assess")):
        status, saved = api.call(method, path + suffix, {})
        assert status == 200
        outputs = saved["outputs"]
        for name in ("audioKey", "familyPageKey"):
            assert outputs[name] == winner["outputs"][name]
        assert outputs["audioKey"] in outputs["audioUrl"]
        assert outputs["familyPageKey"] in outputs["familyPageUrl"]
    assert len(attempts) == 2
    assert s3.get_object(Bucket=bucket, Key=outputs["audioKey"])["Body"].read() == attempts[1]
    page = s3.get_object(Bucket=bucket, Key=outputs["familyPageKey"])["Body"].read().decode()
    assert base64.b64encode(attempts[1]).decode() in page
    assert all(html.escape(line) in page for line in winner["assessment"]["familyHi"])
    runs = store.events(visit_id, EventType.AGENT_RUN)
    assert [event.agent for event in runs] == [AgentName.ASSESSMENT]
