"""The speech-to-text client sends the language with the audio; the endpoint picks the model."""

from __future__ import annotations

import base64
import io
import json

import pytest

from saans.stt import SageMakerTranscriber


class Runtime:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def invoke_endpoint(self, **kw):
        self.calls.append(kw)
        return {"Body": io.BytesIO(json.dumps(self.reply).encode())}


@pytest.mark.parametrize(("language", "model"), [("en", "whisper-base.en"), ("hi", "indicconformer")])
def test_sends_language_and_audio_as_json(language, model):
    rt = Runtime({"text": " hello ", "language": language, "model": model, "ms": 300})
    t = SageMakerTranscriber("saans-stt", client=rt).transcribe(b"RIFFfake", language)
    sent = rt.calls[0]
    assert sent["ContentType"] == "application/json"
    body = json.loads(sent["Body"])
    assert body["language"] == language
    assert base64.b64decode(body["audioBase64"]) == b"RIFFfake"
    assert (t.text, t.provider) == ("hello", model)


def test_rejects_unknown_language():
    with pytest.raises(ValueError, match="language"):
        SageMakerTranscriber("saans-stt", client=Runtime({})).transcribe(b"x", "fr")


def test_missing_text_is_an_error():
    with pytest.raises(RuntimeError, match="no text"):
        SageMakerTranscriber("saans-stt", client=Runtime({"oops": 1})).transcribe(b"x", "en")
