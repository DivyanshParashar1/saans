package org.saans.check

import android.app.Activity
import android.media.MediaPlayer
import android.util.Base64
import kotlinx.coroutines.*
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.*
import android.speech.tts.*
import androidx.compose.runtime.*
import java.text.Normalizer
import java.util.Locale

// The recognizer can hear Didi through the loudspeaker. A sound-level event or
// onBeginningOfSpeech alone cannot distinguish that echo from a caregiver.
private val speechToken = Regex("""[\p{L}\p{M}\p{N}]+""")
private fun speechTokens(text: String): List<String> =
    speechToken.findAll(Normalizer.normalize(text.lowercase(Locale.ROOT), Normalizer.Form.NFC))
        .map { it.value.replace('ँ', 'ं') }.toList()

private class PlaybackFilter(prompt: String) {
    private val words = speechTokens(prompt)
    private val promptWords = words.toSet()
    private val phrases = words.zipWithNext().toSet()
    private val shortAnswers = setOf("yes", "no", "हां", "नहीं", "नही", "haan", "nahi", "nahin")

    fun distinct(text: String): Boolean {
        val heard = speechTokens(text)
        if (heard.isEmpty() || promptWords.isEmpty()) return false
        // Do not forward a mixed transcript containing a phrase copied from the prompt.
        if (heard.zipWithNext().any { it in phrases }) return false
        val novel = heard.filterNot { it in promptWords }
        if (heard.size == 1) return novel.singleOrNull() in shortAnswers
        return novel.distinct().size >= 2 && novel.size * 2 > heard.size
    }
}

class Voice(private val activity: Activity) {
    private val prefs = activity.getSharedPreferences("voice", Activity.MODE_PRIVATE)
    // Honor a previously explicit combined choice until the two switches are saved.
    private val previous = prefs.getBoolean("gnani_polly", false)
    internal var options by mutableStateOf(VoiceOptions(
        gnaniStt = prefs.getBoolean("gnani_stt", previous),
        pollyTts = prefs.getBoolean("polly_tts", previous)
    ))
        private set
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var recording: Job? = null
    private var playback: Job? = null
    private var player: MediaPlayer? = null
    lateinit var polly: (String, Boolean) -> String
    lateinit var sendRecording: (String, String?) -> Unit

    internal fun select(options: VoiceOptions) {
        stop()
        this.options = options
        prefs.edit().putBoolean("gnani_stt", options.gnaniStt)
            .putBoolean("polly_tts", options.pollyTts).remove("gnani_polly").apply()
    }

    var partial by mutableStateOf("")
    var speaking by mutableStateOf(false)
    var listening by mutableStateOf(false)
    var failed by mutableStateOf(false)
    var playbackFailed by mutableStateOf(false)
        private set
    fun failPlayback() { playbackFailed = true; failed = true }
    var interruption: Obj? = null
    private var mic: SpeechRecognizer? = null
    private val main = Handler(Looper.getMainLooper())
    private var generation = 0
    // In memory only. A completed utterance authorizes at most the next recognition attempt.
    private var heardEventId: String? = null
    private var event = ""
    private var words = ""
    private var offset = 0
    private var closed = false
    private var ready: Boolean? = null
    private var pending: (() -> Unit)? = null
    private var playbackTimer: Runnable? = null
    private var micTimer: Runnable? = null

    // Service startup and teardown can throw if an engine is missing or dies.
    // Keep the text workflow usable even if the OEM service is broken.
    private fun <T> safely(block: () -> T): T? = try {
        block()
    } catch (_: RuntimeException) { null }

    private val tts = safely {
        TextToSpeech(activity) { status ->
            main.post {
                if (closed) return@post
                ready = status == TextToSpeech.SUCCESS
                val start = pending
                pending = null
                start?.invoke()
            }
        }
    }

    private fun playbackTimeout(ms: Long, onTimeout: () -> Unit) {
        playbackTimer?.let { main.removeCallbacks(it) }
        playbackTimer = Runnable { onTimeout() }.also { main.postDelayed(it, ms) }
    }

    fun silence(cut: Boolean = false) {
        if (speaking) pauseMic()
        stopPlayback(cut)
    }

    // On automatic interruption only, preserve the same recognition session
    // so we keep the start of the mother's sentence until its final transcript.
    private fun stopPlayback(cut: Boolean) {
        heardEventId = null
        if (speaking && cut && event.isNotEmpty()) {
            interruption = json("eventId" to event,"playedChars" to offset.coerceIn(0,words.length))
        }
        generation++
        pending = null
        playbackTimer?.let { main.removeCallbacks(it) }
        playbackTimer = null
        speaking = false
        playback?.cancel()
        playback = null
        safely { player?.release() }
        player = null
        safely { tts?.stop() }
    }

    fun speak(
        text: String, hi: Boolean, id: String = "",
        mp3: String? = null,
        bargeIn: ((String, String?) -> Unit)? = null,
        after: () -> Unit = {}
    ) {
        if (closed) return
        pauseMic()
        silence()
        if (text.isBlank()) return failPlayback()
        words = text
        event = id
        failed = false
        playbackFailed = false
        speaking = true
        offset = 0
        val key = generation
        fun finish(error: Boolean) {
            if (generation == key) {
                val completed = !error && activity.hasWindowFocus()
                if (error) failPlayback()
                silence(cut = !completed)
                if (!completed) return
                heardEventId = id.takeIf { it.isNotBlank() }
                interruption = null
                val finished = generation
                main.postDelayed({ if (generation == finished && activity.hasWindowFocus()) after() },250)
            }
        }
        fun device() {
            if (key != generation) return
            if (ready != true || tts == null || !activity.hasWindowFocus()) return finish(true)
            val locale = Locale.forLanguageTag(if (hi) "hi-IN" else "en-IN")
            val listener = object : UtteranceProgressListener() {
                override fun onStart(u: String) {
                    if (bargeIn == null || id.isBlank() || u != "$key") return
                    main.post {
                        if (generation == key && speaking && !options.gnaniStt &&
                            mic == null && activity.hasWindowFocus()) {
                            startMic(hi, bargeIn, completedId = null, filter = PlaybackFilter(text))
                        }
                    }
                }
                override fun onDone(u: String) { if (u == "$key") main.post { finish(false) } }
                override fun onError(u: String) { if (u == "$key") main.post { finish(true) } }
                override fun onStop(u: String, interrupted: Boolean) {
                    if (u == "$key") main.post { finish(true) }
                }
                override fun onRangeStart(u: String, start: Int, end: Int, frame: Int) {
                    main.post { if (key == generation && u == "$key") offset = start }
                }
            }
            val started = safely {
                val offline = tts.voices?.firstOrNull {
                    it.locale == locale && !it.isNetworkConnectionRequired &&
                        TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features.orEmpty()
                }
                offline != null &&
                    tts.setVoice(offline) == TextToSpeech.SUCCESS &&
                    tts.setOnUtteranceProgressListener(listener) == TextToSpeech.SUCCESS &&
                    tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "$key") == TextToSpeech.SUCCESS
            }
            if (started != true) return finish(true)
            // A wedged service must never count as completed playback.
            playbackTimeout((text.length * 180L).coerceIn(20_000L, 180_000L)) { finish(true) }
        }
        if (options.pollyTts) {
            // Only natural completion can acknowledge a read-back. A cut has no word timings.
            playbackTimeout((text.length * 180L + 12000L).coerceIn(30000L, 180000L)) { finish(true) }
            playback = scope.launch {
                try {
                    val data = withContext(Dispatchers.IO) {
                        Base64.decode(mp3 ?: polly(text, hi), Base64.DEFAULT)
                    }
                    if (generation != key) return@launch
                    if (!activity.hasWindowFocus() || data.isEmpty()) return@launch finish(true)
                    val active = MediaPlayer()
                    player = active
                    active.setOnErrorListener { _, _, _ -> finish(true); true }
                    active.setOnCompletionListener { finish(false) }
                    active.setOnPreparedListener {
                        if (generation != key) return@setOnPreparedListener
                        if (!activity.hasWindowFocus() || safely { it.start() } == null) {
                            finish(true)
                        } else if (!options.gnaniStt && bargeIn != null && id.isNotBlank()) {
                            startMic(hi, bargeIn, completedId = null, filter = PlaybackFilter(text))
                        }
                    }
                    active.setDataSource(MemoryAudio(data))
                    active.prepareAsync()
                } catch (e: CancellationException) { throw e }
                catch (_: Exception) { finish(true) }
            }
        } else if (ready != null || tts == null) device() else {
            pending = ::device
            playbackTimeout(3500L) { finish(true) }
        }
    }

    private fun pauseMic() {
        partial = ""
        recording?.cancel()
        recording = null
        val old = mic
        mic = null
        micTimer?.let { main.removeCallbacks(it) }
        micTimer = null
        listening = false
        safely { old?.cancel() }
        safely { old?.destroy() }
    }

    fun listen(hi: Boolean, submit: (String, String?) -> Unit) {
        // Move the acknowledgement into this recognizer's callback. Cancellation, errors
        // and permission failures cannot carry it over to a later or typed response.
        if (closed) return
        val completedId = heardEventId
        silence(cut = true)
        pauseMic()
        failed = false
        playbackFailed = false
        if (!options.gnaniStt) return startMic(hi, submit, completedId)
        if (!activity.hasWindowFocus()) return
        listening = true
        recording = scope.launch {
            try {
                val wav = withContext(Dispatchers.IO) { recordAnswer() }
                listening = false
                recording = null
                if (!closed && options.gnaniStt && activity.hasWindowFocus()) sendRecording(wav, completedId)
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { listening = false; failed = true }
        }
    }

    private fun startMic(
        hi: Boolean, submit: (String, String?) -> Unit, completedId: String?,
        filter: PlaybackFilter? = null
    ) {
        fun unavailable() {
            pauseMic()
            // Some engines reject concurrent recognition. Let Didi finish,
            // then use the ordinary post-playback listener in that case.
            if (!speaking) failed = true
        }

        try {
            if (!activity.hasWindowFocus() || !SpeechRecognizer.isOnDeviceRecognitionAvailable(activity)) {
                unavailable()
                return
            }
            val recognizer = SpeechRecognizer.createOnDeviceSpeechRecognizer(activity)
            mic = recognizer
            listening = filter == null
            fun accept(text: String): Boolean {
                if (mic !== recognizer || !activity.hasWindowFocus() || text.isBlank()) return false
                if (filter != null) {
                    if (!filter.distinct(text)) return false
                    if (speaking) {
                        stopPlayback(cut = true)
                        listening = true
                    }
                }
                return true
            }
            recognizer.setRecognitionListener(object : RecognitionListener {
                override fun onBeginningOfSpeech() {}
                override fun onResults(results: Bundle) {
                    if (mic !== recognizer) return
                    val text = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        ?.firstOrNull().orEmpty()
                    if (!accept(text)) return unavailable()
                    pauseMic()
                    // A concurrent listener never inherits a playback acknowledgement.
                    submit(text, completedId)
                }
                override fun onError(error: Int) {
                    if (mic === recognizer) unavailable()
                }
                override fun onReadyForSpeech(p: Bundle?) {}
                override fun onEndOfSpeech() {}
                override fun onRmsChanged(v: Float) {}
                override fun onBufferReceived(b: ByteArray?) {}
                override fun onPartialResults(r: Bundle?) {
                    val text = r?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        ?.firstOrNull().orEmpty()
                    if (accept(text)) partial = text
                }
                override fun onEvent(type: Int, p: Bundle?) {}
            })
            // A late callback from an old recognizer must never stop a new session.
            micTimer = Runnable {
                if (mic === recognizer) unavailable()
            }.also { main.postDelayed(it, 30_000L) }
            recognizer.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS,true)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, if (hi) "hi-IN" else "en-IN"))
        } catch (_: Exception) { unavailable() }
    }
    fun stop() {
        pauseMic()
        silence(true)
        failed = false
        playbackFailed = false
    }
    fun close() {
        closed = true
        scope.cancel()
        stop()
        main.removeCallbacksAndMessages(null)
        safely { tts?.shutdown() }
    }
}
