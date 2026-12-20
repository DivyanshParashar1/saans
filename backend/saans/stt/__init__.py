"""Speech to text for the caregiver's answers.

The app records 16 kHz mono 16-bit WAV in the browser and sends it here. A transcript is only ever text for the
intake agent: it produces suggestion chips the worker confirms, so a transcription mistake cannot change a
finding or the class on its own. The worker also sees the transcript on screen.

Providers, picked from the environment by ``get_transcriber``:

* ``GNANI_API_KEY`` set: Gnani Prisma over REST (checked first).
* ``STT_URL`` set: the same models on this machine via ``infra/stt/serve_local.py`` (local development).
* ``STT_ENDPOINT`` set: IndicConformer (Hindi) and Whisper base.en (English) on a SageMaker endpoint.
* otherwise: ``FakeTranscriber``, a fixed sentence, for tests and local runs only (never in Lambda).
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
            config=Config(read_timeout=5, connect_timeout=1, retries={"total_max_attempts": 1})
            if os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
            else Config(read_timeout=20, connect_timeout=5, retries={"max_attempts": 2, "mode": "standard"}),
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


class GnaniTranscriber:
    """Gnani Prisma over REST: multipart WAV in, ``{"transcript": ...}`` out."""

    name = "gnani"
    URL = "https://api.vachana.ai/stt/v3"

    def __init__(self, api_key: str, model: str | None = None, timeout: float = 30.0) -> None:
        self.api_key = api_key
        self.model = model or os.environ.get("GNANI_STT_MODEL", "prisma-v3.0")
        self.timeout = timeout

    def transcribe(self, wav: bytes, language: str = "hi") -> Transcript:
        import urllib.request
        import uuid

        if language not in ("hi", "en"):
            raise ValueError("language must be 'hi' or 'en'")
        started = time.monotonic()
        boundary = uuid.uuid4().hex
        parts = b""
        for k, v in (("model", self.model), ("language_code", "indic-auto")):
            parts += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        parts += (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="audio_file"; filename="a.wav"\r\n'
                "Content-Type: audio/wav\r\n\r\n"
            ).encode()
            + wav
            + f"\r\n--{boundary}--\r\n".encode()
        )
        req = urllib.request.Request(
            self.URL,
            data=parts,
            headers={
                "X-API-Key-ID": self.api_key,
                "User-Agent": "Saans/1.0 (speech recognition; Python)",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read())
        text = data.get("transcript") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise RuntimeError("gnani returned no transcript")
        return Transcript(
            text.strip(), str(data.get("model") or self.name), int((time.monotonic() - started) * 1000)
        )


class FakeTranscriber:
    """Deterministic stand-in: returns ``FAKE_STT_TEXT`` (or a fixed Hindi answer)."""

    name = "fake"

    def __init__(self, text: str | None = None) -> None:
        self.text = text if text is not None else os.environ.get("FAKE_STT_TEXT", "चार दिन से खांसी है")

    def transcribe(self, wav: bytes, language: str = "hi") -> Transcript:
        return Transcript(self.text, self.name, 0)


_secret_cache: tuple[str, float, str] | None = None


def _gnani_key() -> str:
    """Fetch only on a speech request. Retry failures and pick up rotated keys on warm Lambdas."""
    global _secret_cache
    key = os.environ.get("GNANI_API_KEY", "").strip()
    secret = os.environ.get("GNANI_SECRET_ID")
    if key or not secret:
        return key
    now = time.monotonic()
    if _secret_cache and _secret_cache[0] == secret and now < _secret_cache[1]:
        return _secret_cache[2]
    import boto3
    from botocore.config import Config

    client = boto3.client("secretsmanager", region_name=os.environ.get("AWS_REGION", "ap-southeast-2"),
                          config=Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}))
    value = client.get_secret_value(SecretId=secret)["SecretString"].strip()
    if value.startswith("{"):
        value = json.loads(value).get("GNANI_API_KEY", "")
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError("Gnani key unavailable")
    _secret_cache = (secret, now + 60, value.strip())
    return value.strip()


def get_transcriber(*, require_gnani: bool = False) -> Transcriber:
    timeout = 5.0 if os.environ.get("AWS_LAMBDA_FUNCTION_NAME") else 30.0
    try:
        key = _gnani_key()
    except Exception:
        if require_gnani:
            raise
        key = ""
    if key:
        return GnaniTranscriber(key, timeout=timeout)
    if require_gnani:
        raise RuntimeError("Gnani is not configured")
    url = os.environ.get("STT_URL")
    if url:
        return HttpTranscriber(url, timeout=timeout)
    endpoint = os.environ.get("STT_ENDPOINT")
    if endpoint:
        return SageMakerTranscriber(endpoint)
    if os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        raise RuntimeError("no speech-to-text provider is configured")
    return FakeTranscriber()


__all__ = [
    "AudioError",
    "AudioInfo",
    "FakeTranscriber",
    "GnaniTranscriber",
    "HttpTranscriber",
    "SageMakerTranscriber",
    "Transcriber",
    "Transcript",
    "check_wav",
    "get_transcriber",
]
