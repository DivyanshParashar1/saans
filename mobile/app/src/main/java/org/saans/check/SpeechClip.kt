package org.saans.check

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.sqrt

/** 20 ms frames. Trim leading silence, keep 300 ms of onset, stop after 800 ms of quiet.
 * Never submit an answer cut off by the 30 second limit. */
internal class SpeechClip {
    companion object {
        const val RATE = 16000
        const val FRAME = RATE / 50
    }
    private val samples = ShortArray(RATE * 30)
    private var count = 0
    private var first = -1
    private var voiced = 0
    private var quiet = 0
    private var noise = 60.0

    fun append(frame: ShortArray, size: Int): Boolean {
        require(size in 1..frame.size && count + size <= samples.size)
        frame.copyInto(samples, count, 0, size)
        var power = 0.0
        for (i in 0 until size) power += frame[i].toDouble() * frame[i]
        val rms = sqrt(power / size)
        if (rms > maxOf(220.0, noise * 3.5)) {
            if (first < 0) first = count
            voiced += size
            quiet = 0
        } else {
            quiet += size
            if (first < 0) noise = noise * 0.95 + rms * 0.05
            if (voiced < RATE / 10 && quiet > RATE / 5) {
                first = -1
                voiced = 0
            }
        }
        count += size
        if (voiced >= RATE / 10 && quiet >= RATE * 4 / 5) return true
        check(count < samples.size && (first >= 0 || count < RATE * 10))
        return false
    }

    fun wav(): ByteArray {
        check(first >= 0 && voiced >= RATE / 10 && quiet >= RATE * 4 / 5)
        val start = maxOf(0, first - RATE * 3 / 10)
        val length = (count - start) * 2
        return ByteBuffer.allocate(44 + length).order(ByteOrder.LITTLE_ENDIAN).apply {
            put("RIFF".toByteArray()); putInt(36 + length); put("WAVEfmt ".toByteArray())
            putInt(16); putShort(1); putShort(1); putInt(RATE); putInt(RATE * 2)
            putShort(2); putShort(16); put("data".toByteArray()); putInt(length)
            asShortBuffer().put(samples, start, count - start)
        }.array()
    }
}
