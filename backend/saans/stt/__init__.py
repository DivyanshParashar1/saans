"""Speech to text for the caregiver's answers.

The app records 16 kHz mono 16-bit WAV in the browser and sends it here. A transcript is only ever text for the
intake agent: it produces suggestion chips the worker confirms, so a transcription mistake cannot change a
finding or the class on its own. The worker also sees the transcript on screen.

Providers, picked from the environment by ``get_transcriber``:

* ``STT_URL`` set: the same models on this machine via ``infra/stt/serve_local.py`` (local development).
* ``STT_ENDPOINT`` set: IndicConformer (Hindi) and Whisper base.en (English) on a SageMaker endpoint.
* otherwise: ``FakeTranscriber``, a fixed sentence, for tests.
"""

from __future__ import annotations

import io
import json
import os
import time
import wave
from dataclasses import dataclass
from typing import Any, Protocol

MAX_SECONDS = 30.0
MIN_SECONDS = 0.3
MAX_BYTES = 2_000_000  # 30 s of 16 kHz 16-bit mono is ~960 KB; leave room for 48 kHz recorders


class AudioError(ValueError):
    """The audio cannot be transcribed (wrong format, too long, too short)."""


@dataclass(frozen=True)
class AudioInfo:
    sample_rate: int
    seconds: float


@dataclass(frozen=True)
class Transcript:
    text: str
    provider: str
    latency_ms: int
    confidence: float | None = None


class Transcriber(Protocol):
    name: str

    def transcribe(self, wav: bytes, language: str = "hi") -> Transcript: ...


def check_wav(audio: bytes) -> AudioInfo:
    """Accept only mono 16-bit PCM WAV, 8–48 kHz, between MIN_SECONDS and MAX_SECONDS long."""
    if len(audio) > MAX_BYTES:
        raise AudioError(f"audio is larger than {MAX_BYTES // 1000} KB")
    try:
        with wave.open(io.BytesIO(audio)) as w:
            channels, width, rate, frames = (
                w.getnchannels(),
                w.getsampwidth(),
                w.getframerate(),
                w.getnframes(),
            )
    except (wave.Error, EOFError) as e:
        raise AudioError("audio must be a WAV file (16-bit PCM, mono)") from e
    if channels != 1 or width != 2:
        raise AudioError("audio must be mono 16-bit PCM")
    if not 8000 <= rate <= 48000:
        raise AudioError("sample rate must be between 8 and 48 kHz")
    seconds = frames / rate
    if seconds < MIN_SECONDS:
        raise AudioError("audio is too short")
    if seconds > MAX_SECONDS:
        raise AudioError(f"audio is longer than {int(MAX_SECONDS)} seconds")
    return AudioInfo(rate, seconds)


class SageMakerTranscriber:
    """IndicConformer behind a SageMaker endpoint: WAV in, ``{"text": ...}`` out."""

    name = "indicconformer"

    def __init__(self, endpoint: str, region: str | None = None, *, client: Any = None) -> None:
        import boto3
        from botocore.config import Config

        self.endpoint = endpoint
        self._client = client or boto3.client(
            "sagemaker-runtime",
            region_name=region or os.environ.get("AWS_REGION", "ap-southeast-2"),
            config=Config(
                read_timeout=20, connect_timeout=5, retries={"max_attempts": 2, "mode": "standard"}
            ),
        )

    def transcribe(self, wav: bytes, language: str = "hi") -> Transcript:
        """``language`` "hi" (IndicConformer) or "en" (Whisper English), chosen inside the endpoint."""
        import base64

        if language not in ("hi", "en"):
            raise ValueError("language must be 'hi' or 'en'")
        started = time.monotonic()
        resp = self._client.invoke_endpoint(
            EndpointName=self.endpoint,
            ContentType="application/json",
            Accept="application/json",
            Body=json.dumps({"language": language, "audioBase64": base64.b64encode(wav).decode("ascii")}),
        )
        data = json.loads(resp["Body"].read())
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise RuntimeError("speech endpoint returned no text")
        provider = data.get("model") or self.name
        return Transcript(text.strip(), str(provider), int((time.monotonic() - started) * 1000))


class HttpTranscriber:
    """The same models served on this machine by ``infra/stt/serve_local.py`` (local development)."""

    name = "local"

    def __init__(self, url: str, timeout: float = 30.0) -> None:
        self.url = url.rstrip("/") + "/transcribe"
        self.timeout = timeout

    def transcribe(self, wav: bytes, language: str = "hi") -> Transcript:
        import base64
        import urllib.request

        if language not in ("hi", "en"):
            raise ValueError("language must be 'hi' or 'en'")
        started = time.monotonic()
        body = json.dumps({"language": language, "audioBase64": base64.b64encode(wav).decode("ascii")})
        req = urllib.request.Request(
            self.url, data=body.encode(), headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read())
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise RuntimeError("speech server returned no text")
        provider = data.get("model") or self.name
        return Transcript(text.strip(), str(provider), int((time.monotonic() - started) * 1000))


class FakeTranscriber:
    """Deterministic stand-in: returns ``FAKE_STT_TEXT`` (or a fixed Hindi answer)."""

    name = "fake"

    def __init__(self, text: str | None = None) -> None:
        self.text = text if text is not None else os.environ.get("FAKE_STT_TEXT", "चार दिन से खांसी है")

    def transcribe(self, wav: bytes, language: str = "hi") -> Transcript:
        return Transcript(self.text, self.name, 0)


def get_transcriber() -> Transcriber:
    url = os.environ.get("STT_URL")
    if url:
        return HttpTranscriber(url)
    endpoint = os.environ.get("STT_ENDPOINT")
    if endpoint:
        return SageMakerTranscriber(endpoint)
    return FakeTranscriber()


__all__ = [
    "AudioError",
    "AudioInfo",
    "FakeTranscriber",
    "HttpTranscriber",
    "SageMakerTranscriber",
    "Transcriber",
    "Transcript",
    "check_wav",
    "get_transcriber",
]
