"""Static Android speech contracts. Device playback and ASR still require a phone."""

from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "mobile/app/src/main/java/org/saans/check"
VOICE = (SRC / "Voice.kt").read_text(encoding="utf-8")
SESSION = (SRC / "Session.kt").read_text(encoding="utf-8")


def test_independent_speech_choices_persist_and_gate_audio():
    settings = (SRC / "MainActivity.kt").read_text(encoding="utf-8")
    for pref, flag in (("gnani_stt", "gnaniStt"), ("polly_tts", "pollyTts")):
        assert f'getBoolean("{pref}", previous)' in VOICE
        assert f'putBoolean("{pref}", options.{flag})' in VOICE
        assert f"voice.options.copy({flag} = it)" in settings
    assert "role = Role.Switch" in settings
    assert "if (options.pollyTts)" in VOICE
    assert "if (route.replyAudio && mp3.isBlank())" in SESSION and "voice.failPlayback()" in SESSION
    assert "options.gnaniStt && activity.hasWindowFocus()) sendRecording" in VOICE
    assert "if (voice.options.gnaniStt && !busy" in SESSION
    assert '"audioBase64",recording' in SESSION
    assert 'api.polly(words, hindi)' in SESSION


def test_only_opted_in_live_dialogue_can_start_recognition_during_playback():
    assert "bargeIn = if (handsFree && page == Page.TALK) ::send else null" in SESSION
    assert "bargeIn: ((String, String?) -> Unit)? = null" in VOICE
    start = VOICE.split("override fun onStart(", 1)[1].split("override fun onDone(", 1)[0]
    assert "generation == key" in start and "activity.hasWindowFocus()" in start
    assert "!options.gnaniStt" in start
    assert "completedId = null, filter = PlaybackFilter(text)" in start
    assert "createOnDeviceSpeechRecognizer" in VOICE


def test_barge_in_rejects_echo_and_reserves_submission_for_final_results():
    accept = VOICE.split("fun accept(text:", 1)[1].split("recognizer.setRecognitionListener", 1)[0]
    assert accept.index("!filter.distinct(text)") < accept.index("stopPlayback(cut = true)")
    assert "mic !== recognizer" in accept
    assert "pauseMic()" not in accept
    partial = VOICE.split("override fun onPartialResults", 1)[1].split("override fun onEvent", 1)[0]
    assert "accept(text)" in partial and "submit(" not in partial
    final = VOICE.split("override fun onResults", 1)[1].split("override fun onError", 1)[0]
    assert final.index("!accept(text)") < final.index("submit(text, completedId)")


def test_interruption_invalidates_playback_and_wins_over_acknowledgement():
    cut = VOICE.split("private fun stopPlayback(", 1)[1].split("fun speak(", 1)[0]
    assert "heardEventId = null" in cut and "generation++" in cut
    assert '"playedChars" to offset.coerceIn(0,words.length)' in cut
    assert 'if (cut != null) body.put("interrupted",cut)' in SESSION
    assert "else if (previous.isNotBlank() && heardEventId == previous" in SESSION
