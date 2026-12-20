package org.saans.check

import org.junit.Assert.*
import org.junit.Test

class VoiceOptionsTest {
    @Test fun newDeviceKeepsAudioLocal() {
        val options = VoiceOptions()
        assertFalse(options.gnaniStt)
        assertFalse(options.pollyTts)
        assertEquals(VoiceRoute(false, false), options.route(hasRecording = false, autoplay = true))
    }

    @Test fun recordedTurnsUseGnaniAndOnlyRequestPollyIfSelected() {
        val gnani = VoiceOptions(gnaniStt = true)
        assertEquals(VoiceRoute(true, false), gnani.route(hasRecording = true, autoplay = true))
        val both = gnani.copy(pollyTts = true)
        assertEquals(VoiceRoute(true, true), both.route(hasRecording = true, autoplay = true))
        assertEquals(VoiceRoute(true, false), both.route(hasRecording = true, autoplay = false))
    }

    @Test fun typedAndDeviceRecognizedTurnsNeverRequireGnani() {
        for (gnani in listOf(true, false)) {
            val polly = VoiceOptions(gnaniStt = gnani, pollyTts = true)
            assertEquals(VoiceRoute(true, true), polly.route(hasRecording = false, autoplay = true))
            assertEquals(VoiceRoute(false, false), polly.route(hasRecording = false, autoplay = false))
            val local = polly.copy(pollyTts = false)
            assertEquals(VoiceRoute(false, false), local.route(hasRecording = false, autoplay = true))
        }
    }

    @Test(expected = IllegalStateException::class)
    fun pollyDoesNotAuthorizeMicrophoneUpload() {
        VoiceOptions(pollyTts = true).route(hasRecording = true, autoplay = true)
    }
}
