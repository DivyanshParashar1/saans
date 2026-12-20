package org.saans.check

import org.junit.Assert.*
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder

class SpeechClipTest {
    private val silence = ShortArray(SpeechClip.FRAME)
    private val voice = ShortArray(SpeechClip.FRAME) { if (it % 2 == 0) 1500 else -1500 }

    @Test fun shortAnswerKeepsOnsetAndWritesPcmWav() {
        val clip = SpeechClip()
        repeat(60) { assertFalse(clip.append(silence, silence.size)) }
        repeat(10) { assertFalse(clip.append(voice, voice.size)) }
        repeat(39) { assertFalse(clip.append(silence, silence.size)) }
        assertTrue(clip.append(silence, silence.size))
        val bytes = clip.wav()
        assertEquals("RIFF", String(bytes, 0, 4))
        val buf = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        assertEquals(16000, buf.getInt(24))
        assertEquals(1, buf.getShort(22).toInt())
        assertEquals(16, buf.getShort(34).toInt())
        assertEquals(bytes.size - 44, buf.getInt(40))
        assertEquals(1500, buf.getShort(44 + 4800 * 2).toInt())
    }

    @Test(expected = IllegalStateException::class) fun noiseBlipTimesOut() {
        val clip = SpeechClip()
        clip.append(voice, voice.size)
        repeat(500) { clip.append(silence, silence.size) }
    }

    @Test(expected = IllegalStateException::class) fun rejectTruncatedUtterance() {
        val clip = SpeechClip()
        repeat(1500) { clip.append(voice, voice.size) }
    }
}
