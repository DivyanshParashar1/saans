"""POST /visits/{id}/talk: the conversation turn over HTTP, with a scripted chat model and fake speech."""

from __future__ import annotations

import base64
import io
import json
import wave

import pytest

from saans import stt
from saans.api import app
from saans.api.local import seed
from saans.chat import ToolCall
from saans.chat.fake import FakeChatClient, FakeTurn
from saans.outputs import speech

ANM = "dev-anm-sunita"
CONVULSIONS = "danger_signs.convulsions"


def wav_b64(seconds=1.0, rate=16000) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00" * int(seconds * rate) * 2)
    return base64.b64encode(buf.getvalue()).decode()


class Talk:
    def __init__(self, store, ids, monkeypatch):
        self.store, self.ids, self.mp = store, ids, monkeypatch
        self.chat = FakeChatClient()
        self.audio: bytes | None = None
        monkeypatch.setattr("saans.chat.config.get_chat_client", lambda *a, **k: self.chat)
        monkeypatch.setattr(speech, "reply_audio", lambda text, language="en", speech=None: self.audio)

    def script(self, *turns):
        self.chat = FakeChatClient(list(turns))

    def call(self, method, path, body=None):
        path, _, qs = path.partition("?")
        query = dict(kv.split("=") for kv in qs.split("&")) if qs else None
        event = {
            "rawPath": path,
            "queryStringParameters": query,
            "requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": {"sub": ANM}}}},
            "body": json.dumps(body) if body is not None else None,
        }
        out = app.handler(event, None)
        return out["statusCode"], json.loads(out["body"])

    def visit(self, child="child Aarav childId"):
        status, v = self.call("POST", "/visits", {"childId": self.ids[child]})
        assert status == 201
        return v["visitId"]

    def talk(self, vid, body=None):
        return self.call("POST", f"/visits/{vid}/talk", body if body is not None else {})


@pytest.fixture
def t(store, monkeypatch):
    ids = seed(store)
    app.set_store(store)
    yield Talk(store, ids, monkeypatch)
    app.set_store(None)


def note(fact=CONVULSIONS, value=True, quote="fits"):
    return FakeTurn("", [ToolCall("n1", "note_finding", {"fact": fact, "value": value, "quote": quote})])


def confirm(fact=CONVULSIONS, ok=True):
    return FakeTurn("", [ToolCall("c1", "confirm_finding", {"fact": fact, "confirmed": ok})])


def test_start_returns_the_contract_shape(t):
    vid = t.visit()
    t.script(FakeTurn("Hello Kavita, I am Saans Didi. What is troubling Aarav?"))
    t.audio = b"ID3-mp3"
    status, out = t.talk(vid)
    assert status == 200
    assert set(out) == {
        "visit", "language", "transcript", "heard", "reply", "replyAudioBase64", "understood", "missing",
        "done", "timings", "error",
    }  # fmt: skip
    assert out["language"] == "en" and out["heard"] is True and out["transcript"] is None
    assert out["reply"]["text"].startswith("Hello Kavita") and out["reply"]["eventId"]
    assert base64.b64decode(out["replyAudioBase64"]) == b"ID3-mp3"
    assert out["understood"] == [] and out["done"] is False and out["error"] is None
    assert "danger_signs.convulsions" in out["missing"] and "breath_rate" not in out["missing"]
    assert set(out["timings"]) == {"sttMs", "chatMs", "ttsMs", "totalMs"}
    assert out["visit"]["visitId"] == vid and out["visit"]["status"] == "INTAKE"
    assert out["visit"]["display"]["childName"] == "Aarav"


def test_no_voice_gives_null_audio(t):
    vid = t.visit()
    t.script(FakeTurn("Hello. What is troubling Aarav?"))
    assert t.talk(vid)[1]["replyAudioBase64"] is None


def test_starting_twice_does_not_talk_again(t):
    vid = t.visit()
    t.script(FakeTurn("Hello. What is troubling Aarav?"))
    first = t.talk(vid)[1]
    again = t.talk(vid)[1]
    assert again["reply"]["eventId"] == first["reply"]["eventId"] and len(t.chat.calls) == 1


def test_note_then_confirm_writes_the_finding_with_its_source(t):
    vid = t.visit()
    t.script(FakeTurn("Hello."))
    t.talk(vid)
    t.script(note(), FakeTurn("So he had fits, is that right?"))
    out = t.talk(vid, {"text": "he had fits"})[1]
    assert out["understood"][0]["status"] == "PENDING" and out["understood"][0]["quote"] == "fits"
    assert out["visit"]["findings"]["dangerSigns"] == {}

    t.script(confirm(), FakeTurn("Thank you. Is he very sleepy?"))
    out = t.talk(vid, {"text": "haan"})[1]
    assert out["understood"][0]["status"] == "CONFIRMED" and CONVULSIONS not in out["missing"]
    finding = out["visit"]["findings"]["dangerSigns"]["convulsions"]
    assert finding["value"] is True and finding["source"] == "AGENT_SUGGESTED_CONFIRMED"
    chips = t.call("GET", f"/visits/{vid}/events?type=SUGGESTION")[1]
    assert chips[0]["status"] == "CONFIRMED" and chips[0]["decidedBy"] == "caregiver:readback"
    edits = t.call("GET", f"/visits/{vid}/events", None)[1]
    assert any(e["type"] == "EDIT" and e["by"] == "caregiver:readback" for e in edits)
    runs = [e for e in edits if e["type"] == "AGENT_RUN"]
    assert len(runs) == 3 and runs[1]["tools"][0]["name"] == "note_finding"


def test_a_clear_no_dismisses(t):
    vid = t.visit()
    t.script(FakeTurn("Hello."))
    t.talk(vid)
    t.script(note(), FakeTurn("So he had fits, is that right?"))
    t.talk(vid, {"text": "fits"})
    t.script(confirm(ok=False), FakeTurn("Alright."))
    out = t.talk(vid, {"text": "नहीं"})[1]
    assert out["understood"][0]["status"] == "DENIED" and CONVULSIONS in out["missing"]


def test_english_and_hindi_turns_are_stored_in_their_own_field(t):
    vid = t.visit()
    t.script(FakeTurn("Hello."))
    t.talk(vid)
    t.script(FakeTurn("Okay. Is he drinking?"))
    t.talk(vid, {"text": "he coughs"})
    t.script(FakeTurn("ठीक है। क्या वह दूध पी रहा है?"))
    out = t.talk(vid, {"text": "खाँसी है", "language": "hi"})[1]
    assert out["language"] == "hi" and out["visit"]["intake"]["language"] == "hi"
    turns = t.call("GET", f"/visits/{vid}/events?type=TURN")[1]
    assert [(x["speaker"], x.get("textEn"), x["textHi"]) for x in turns] == [
        ("AGENT", "Hello.", ""),
        ("CAREGIVER", "he coughs", ""),
        ("AGENT", "Okay. Is he drinking?", ""),
        ("CAREGIVER", None, "खाँसी है"),
        ("AGENT", None, "ठीक है। क्या वह दूध पी रहा है?"),
    ]


def test_spoken_turn_is_transcribed_with_the_visit_language(t):
    vid = t.visit()
    seen = []

    class Scripted:
        name = "scripted"

        def transcribe(self, wav, language="hi"):
            seen.append(language)
            return stt.Transcript("he coughs", "scripted", 42, 0.9)

    t.mp.setattr(stt, "get_transcriber", lambda: Scripted())
    t.script(FakeTurn("I see. Is he drinking?"))
    out = t.talk(vid, {"audioBase64": wav_b64()})[1]
    assert seen == ["en"] and out["transcript"] == "he coughs" and out["heard"] is True
    assert out["timings"]["sttMs"] == 42
    t.script(FakeTurn("ठीक है। क्या वह दूध पी रहा है?"))
    t.talk(vid, {"audioBase64": wav_b64(), "language": "hi"})
    assert seen == ["en", "hi"]
    said = [e for e in t.call("GET", f"/visits/{vid}/events?type=TURN")[1] if e["speaker"] == "CAREGIVER"]
    assert said[0]["sttConfidence"] == 0.9


def test_speech_failure_changes_nothing(t):
    vid = t.visit()

    class Broken:
        def transcribe(self, wav, language="hi"):
            raise TimeoutError("endpoint down")

    t.mp.setattr(stt, "get_transcriber", lambda: Broken())
    before = t.call("GET", f"/visits/{vid}")[1]
    status, out = t.talk(vid, {"audioBase64": wav_b64()})
    assert status == 200 and out == {"transcript": None, "heard": False, "error": "speech_unavailable"}
    assert t.call("GET", f"/visits/{vid}")[1] == before
    assert t.call("GET", f"/visits/{vid}/events?type=TURN")[1] == []


def test_silence_is_not_heard(t):
    vid = t.visit()

    class Silent:
        def transcribe(self, wav, language="hi"):
            return stt.Transcript("  ", "s", 1)

    t.mp.setattr(stt, "get_transcriber", lambda: Silent())
    assert t.talk(vid, {"audioBase64": wav_b64()})[1] == {"transcript": "", "heard": False}
    assert t.call("GET", f"/visits/{vid}/events?type=TURN")[1] == []


def test_chat_failure_gives_the_bank_question_and_the_visit_continues(t):
    vid = t.visit()

    class Down:
        model_id = "down"

        def stream(self, *a, **k):
            from saans.chat import ChatError

            raise ChatError("down")

    t.chat = Down()
    out = t.talk(vid, {"text": "he coughs"})[1]
    assert out["error"] == "chat_unavailable" and out["done"] is False
    assert out["reply"]["text"] == "Is the child unable to drink or eat anything?"
    t.script(FakeTurn("Okay. Has he had fits?"))
    assert t.talk(vid, {"text": "no"})[1]["error"] is None


def test_unconfigured_chat_provider_also_falls_back(t):
    vid = t.visit()

    def boom(*a, **k):
        raise RuntimeError("bad config")

    t.mp.setattr("saans.chat.config.get_chat_client", boom)
    out = t.talk(vid, {"text": "he coughs"})[1]
    assert out["error"] == "chat_unavailable" and out["reply"]["text"]


def test_interrupted_is_remembered_and_cut_in_the_history(t):
    vid = t.visit()
    t.script(FakeTurn("Hello Kavita, I am Saans Didi. What is troubling Aarav?"))
    first = t.talk(vid)[1]
    t.script(FakeTurn("I see. Is he drinking?"))
    out = t.talk(
        vid, {"text": "he coughs", "interrupted": {"eventId": first["reply"]["eventId"], "playedChars": 5}}
    )[1]
    assert out["visit"]["intake"]["interrupted"] == {first["reply"]["eventId"]: 5}
    assert t.chat.calls[0]["messages"][1].text == "Hello…"


def test_finishing_moves_the_visit_to_exam(t):
    vid = t.visit()
    t.script(FakeTurn("Hello."))
    t.talk(vid)
    # answer every askable fact through the findings route, as the nurse could on Review
    for name in (
        "cannotDrinkOrFeed", "vomitsEverything", "convulsions", "lethargicOrUnconscious", "stridorWhenCalm",
    ):  # fmt: skip
        t.call(
            "PATCH",
            f"/visits/{vid}/findings",
            {"field": f"dangerSigns.{name}", "value": False, "source": "CAREGIVER_ANSWER"},
        )
    for name in ("cyanosis", "coldHandsAndFeet", "gaspingOrIrregularBreathing"):
        t.call(
            "PATCH",
            f"/visits/{vid}/findings",
            {"field": f"redFlags.{name}", "value": False, "source": "CAREGIVER_ANSWER"},
        )
    t.call(
        "PATCH", f"/visits/{vid}/findings", {"field": "coughDays", "value": 3, "source": "CAREGIVER_ANSWER"}
    )
    t.script(
        FakeTurn("", [ToolCall("f", "finish_conversation", {})]),
        FakeTurn("Thank you. The nurse will now examine Aarav."),
    )
    out = t.talk(vid, {"text": "that is all"})[1]
    assert out["done"] is True and out["visit"]["status"] == "EXAM" and out["missing"] == []
    assert t.talk(vid, {"text": "more"})[0] == 400  # intake is over


@pytest.mark.parametrize(
    "body",
    [
        {"text": ""},
        {"text": 5},
        {"language": "fr"},
        {"language": 1},
        {"audioBase64": ""},
        {"audioBase64": "not base64!!"},
        {"audioBase64": base64.b64encode(b"ID3 mp3").decode()},
        {"text": "x", "interrupted": {"eventId": "a"}},
        {"text": "x", "interrupted": {"eventId": "a", "playedChars": -1}},
        {"text": "x", "interrupted": {"eventId": 3, "playedChars": 1}},
        {"text": "x", "interrupted": "soon"},
    ],
)
def test_bad_requests_are_rejected(t, body):
    vid = t.visit()
    assert t.talk(vid, body)[0] == 400
    assert t.call("GET", f"/visits/{vid}/events?type=TURN")[1] == []


def test_a_non_object_body_is_rejected(t):
    vid = t.visit()
    assert t.call("POST", f"/visits/{vid}/talk", ["x"])[0] == 400


# ------------------------------------------------------------------------------------------ the voice


class FakePolly:
    def __init__(self):
        self.calls = []

    def synthesize_speech(self, **kw):
        self.calls.append(kw)
        return {"AudioStream": io.BytesIO(b"mp3-bytes")}


def test_reply_audio_uses_kajal_generative_and_the_language(monkeypatch):
    monkeypatch.delenv("POLLY_ENGINE", raising=False)
    polly = FakePolly()
    s = speech.PollySpeech("bucket", polly=polly, s3=object())
    assert speech.reply_audio("Hello", "en", s) == b"mp3-bytes"
    assert speech.reply_audio("नमस्ते", "hi", s) == b"mp3-bytes"
    en, hi = polly.calls
    assert (en["VoiceId"], en["Engine"], en["LanguageCode"], en["OutputFormat"]) == (
        "Kajal",
        "generative",
        "en-IN",
        "mp3",
    )
    assert hi["LanguageCode"] == "hi-IN"
    monkeypatch.setenv("POLLY_ENGINE", "neural")
    speech.reply_audio("Hello", "en", s)
    assert polly.calls[-1]["Engine"] == "neural"


def test_reply_audio_is_none_when_off_or_failing(monkeypatch):
    monkeypatch.delenv("OUTPUT_BUCKET", raising=False)
    assert speech.reply_audio("Hello", "en") is None

    class Broken(FakePolly):
        def synthesize_speech(self, **kw):
            raise RuntimeError("throttled")

    assert speech.reply_audio("Hello", "en", speech.PollySpeech("b", polly=Broken(), s3=object())) is None
    assert speech.reply_audio("", "en") is None
