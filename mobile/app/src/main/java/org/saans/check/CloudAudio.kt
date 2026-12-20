package org.saans.check

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaDataSource
import android.media.MediaRecorder
import android.util.Base64
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive

// Called only from the microphone permission callback or a subsequent hands-free turn.
@SuppressLint("MissingPermission")
internal suspend fun recordAnswer(): String {
    val rate = SpeechClip.RATE
    val mono = AudioFormat.CHANNEL_IN_MONO
    val format = AudioFormat.ENCODING_PCM_16BIT
    val minimum = AudioRecord.getMinBufferSize(rate, mono, format)
    check(minimum > 0)
    val recorder = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, rate, mono, format,
        maxOf(minimum * 2, 4 * SpeechClip.FRAME))
    try {
        val clip = SpeechClip()
        val frame = ShortArray(SpeechClip.FRAME)
        currentCoroutineContext().ensureActive()
        recorder.startRecording()
        check(recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING)
        while (true) {
            currentCoroutineContext().ensureActive()
            val read = recorder.read(frame, 0, frame.size)
            if (clip.append(frame, read)) return Base64.encodeToString(clip.wav(), Base64.NO_WRAP)
        }
    } finally {
        recorder.release()
    }
}

/** MP3s stay in memory and are released with the player. */
internal class MemoryAudio(private val data: ByteArray) : MediaDataSource() {
    override fun getSize() = data.size.toLong()
    override fun close() {}
    override fun readAt(position: Long, buffer: ByteArray, offset: Int, size: Int): Int {
        if (size == 0) return 0
        if (position < 0 || position >= data.size) return -1
        val start = position.toInt()
        val n = minOf(size, data.size - start)
        data.copyInto(buffer, offset, start, start + n)
        return n
    }
}
