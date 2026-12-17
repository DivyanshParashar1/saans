import io
import json

import pytest
from botocore.exceptions import ClientError

from saans.llm.factory import get_model_client
from saans.llm.fake import FakeModelClient, extract_labels
from saans.llm.sagemaker import ModelCallError, SageMakerChatClient, parse_reply


class FakeRuntime:
    def __init__(self, replies):
        self.replies, self.bodies = list(replies), []

    def invoke_endpoint(self, **kw):
        self.bodies.append(json.loads(kw["Body"]))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return {"Body": io.BytesIO(json.dumps(r).encode())}


def client_error(code, status=400):
    return ClientError(
        {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}, "InvokeEndpoint"
    )


def make(replies, **kw):
    return SageMakerChatClient("ep", client=FakeRuntime(replies), sleep=lambda s: None, **kw)


def test_openai_shape_and_request_body():
    c = make([{"choices": [{"message": {"content": "hello"}}]}])
    assert c.generate("sys", [{"role": "user", "content": "hi"}], 50, 0.2) == "hello"
    body = c._client.bodies[0]
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["max_tokens"] == 50 and body["temperature"] == 0.2


def test_generated_text_shape():
    assert parse_reply([{"generated_text": "abc"}]) == "abc"
    assert parse_reply({"generated_text": "abc"}) == "abc"


def test_retries_throttling_then_succeeds():
    c = make([client_error("ThrottlingException", 429), {"choices": [{"message": {"content": "ok"}}]}])
    assert c.generate("s", [], 10) == "ok"


def test_gives_up_after_two_retries():
    c = make([client_error("ThrottlingException", 429)] * 3)
    with pytest.raises(ModelCallError):
        c.generate("s", [], 10)
    assert c._client.replies == []


def test_client_errors_are_not_retried():
    c = make([client_error("ValidationError", 400), {"choices": [{"message": {"content": "x"}}]}])
    with pytest.raises(ModelCallError):
        c.generate("s", [], 10)
    assert len(c._client.replies) == 1


def test_factory(monkeypatch):
    monkeypatch.delenv("MEDGEMMA_ENDPOINT", raising=False)
    assert isinstance(get_model_client(), FakeModelClient)
    monkeypatch.setenv("MEDGEMMA_ENDPOINT", "medgemma-ep")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")
    assert get_model_client().model_id == "sagemaker:medgemma-ep"


def test_fake_extraction():
    out = extract_labels("हाँ झटके आए थे, और तीन दिन से खाँसी है")
    assert out["convulsions"] is True and out["cough_days"] == 3 and out["drowsy"] is None
    assert extract_labels("झटके नहीं आए")["convulsions"] is False
