package org.saans.check

/** Device preferences. A typed turn never needs a microphone or transcription. */
internal data class VoiceOptions(val gnaniStt: Boolean = false, val pollyTts: Boolean = false) {
    fun route(hasRecording: Boolean, autoplay: Boolean): VoiceRoute {
        check(!hasRecording || gnaniStt) { "Audio capture requires Gnani recognition" }
        val requestPolly = pollyTts && autoplay
        return VoiceRoute(useVoiceEndpoint = hasRecording || requestPolly, replyAudio = requestPolly)
    }
}

internal data class VoiceRoute(val useVoiceEndpoint: Boolean, val replyAudio: Boolean)
