"""Spoken answers: the audio route transcribes, then runs the same intake turn as typed text."""

from __future__ import annotations

import base64
import io
import json
import wave

import pytest

from saans import stt


def wav_bytes(seconds=1.0, rate=16000, channels=1, width=2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00" * int(seconds * rate) * channels * width)
    return buf.getvalue()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.mark.parametrize(
    "audio,ok",
    [
        (wav_bytes(), True),
        (wav_bytes(rate=48000), True),
        (wav_bytes(rate=8000), True),
        (wav_bytes(channels=2), False),
        (wav_bytes(width=1), False),
        (wav_bytes(rate=4000), False),
        (wav_bytes(seconds=0.1), False),
        (wav_bytes(seconds=31), False),
        (b"RIFF....WAVEjunk", False),
        (b"ID3\x03 an mp3 file", False),
        (b"x" * (stt.MAX_BYTES + 1), False),
    ],
)
def test_check_wav(audio, ok):
    if ok:
        assert stt.check_wav(audio).seconds > 0
    else:
        with pytest.raises(stt.AudioError):
            stt.check_wav(audio)


class Scripted:
    name = "scripted"

    def __init__(self, text=None, error=None):
        self.text, self.error, self.calls = text, error, 0

    def transcribe(self, wav, language="hi"):
        self.calls += 1
        if self.error:
            raise self.error
        return stt.Transcript(self.text, self.name, 42)


@pytest.fixture
def speech(monkeypatch):
    def use(t):
        monkeypatch.setattr(stt, "get_transcriber", lambda: t)
        return t

    return use


def test_spoken_answer_runs_the_intake_turn(api, speech):
    speech(Scripted("teen din se khansi"))
    vid = api.start_visit()
    status, out = api.call("POST", f"/visits/{vid}/intake/audio", {"audioBase64": b64(wav_bytes())})
    assert status == 200 and out["heard"] is True
    assert out["transcript"] == "teen din se khansi" and out["sttProvider"] == "scripted"
    assert len(out["suggestions"]) == 2 and out["questionHi"]
    assert out["visit"]["complaint"]["transcript"] == "teen din se khansi"
    turns = api.call("GET", f"/visits/{vid}/events", query={"type": "TURN"})[1]
    said = [t for t in turns if t["speaker"] == "CAREGIVER"]
    assert said[0]["textHi"] == "teen din se khansi"
    assert "audioKey" not in said[0]  # no audio consent, no stored recording


def test_speech_failure_asks_again_without_touching_the_visit(api, speech):
    speech(Scripted(error=TimeoutError("endpoint down")))
    vid = api.start_visit()
    before = api.call("GET", f"/visits/{vid}")[1]
    status, out = api.call("POST", f"/visits/{vid}/intake/audio", {"audioBase64": b64(wav_bytes())})
    assert status == 200 and out == {"transcript": None, "heard": False, "error": "speech_unavailable"}
    after = api.call("GET", f"/visits/{vid}")[1]
    assert after["intake"] == before["intake"] and after.get("complaint") == before.get("complaint")


def test_silence_is_not_an_answer(api, speech):
    speech(Scripted(""))
    vid = api.start_visit()
    status, out = api.call("POST", f"/visits/{vid}/intake/audio", {"audioBase64": b64(wav_bytes())})
    assert status == 200 and out == {"transcript": "", "heard": False}
    assert api.call("GET", f"/visits/{vid}/events", query={"type": "SUGGESTION"})[1] == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"audioBase64": ""},
        {"audioBase64": 123},
        {"audioBase64": "not base64!!"},
        {"audioBase64": b64(b"ID3 mp3 bytes")},
        {"audioBase64": b64(wav_bytes(channels=2))},
        {"audioBase64": b64(wav_bytes(seconds=40))},
    ],
)
def test_bad_audio_is_rejected_before_transcription(api, speech, body):
    t = speech(Scripted("should not be called"))
    vid = api.start_visit()
    status, out = api.call("POST", f"/visits/{vid}/intake/audio", body)
    assert status == 400 and t.calls == 0, json.dumps(out)[:200]


def test_audio_after_intake_is_over(api, speech):
    speech(Scripted("khansi"))
    vid = api.start_visit()
    api.agents["done"] = True
    api.call("POST", f"/visits/{vid}/intake", {"text": "khansi"})
    assert api.call("POST", f"/visits/{vid}/intake/audio", {"audioBase64": b64(wav_bytes())})[0] == 400
