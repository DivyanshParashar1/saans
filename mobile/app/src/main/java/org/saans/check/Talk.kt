package org.saans.check

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
fun Session.Talk() {
    val done = turn.optBoolean("done")
    val reply = turn.obj("reply")
    val prompt = reply.str("text")
    val focus = LocalFocusManager.current
    Panel(Mint) {
        Row(full, verticalAlignment = Alignment.CenterVertically) {
            Text(t("साँस दीदी", "Saans Didi"), Modifier.weight(1f), fontSize = 18.sp,
                fontWeight = FontWeight.Bold, color = Teal)
            if (voice.speaking) {
                TextButton(onClick = { handsFree = false; voice.silence(true) }) {
                    Copy(t("आवाज़ रोकें", "Stop voice"))
                }
            } else if (!voice.listening && prompt.isNotBlank()) {
                TextButton(enabled = !busy, onClick = {
                    focus.clearFocus()
                    handsFree = false
                    voice.speak(prompt, turn.str("language") != "en", reply.str("eventId"))
                }) { Copy(t("फिर सुनें", "Replay")) }
            }
        }
        val options = voice.options
        if (options.gnaniStt || options.pollyTts) {
            val recognition = if (options.gnaniStt) "Gnani" else t("फ़ोन", "Device")
            val playback = if (options.pollyTts) "Amazon Polly" else t("फ़ोन", "Device")
            Text(t("माइक · $recognition   आवाज़ · $playback", "Mic · $recognition   Voice · $playback"),
                color = Teal, fontSize = 15.sp)
        }
        if (prompt.isNotBlank()) Copy(prompt)
        else if (busy) Copy("…")
        else if (error.isNotBlank() && text.isBlank() && !done && !stale) {
            Action(t("फिर से कोशिश करें", "Retry conversation")) { retryConversation() }
        }
        if (voice.failed) {
            val reason = when {
                voice.playbackFailed && options.pollyTts -> t("Amazon Polly से आवाज़ नहीं मिली। फिर सुनें या ऊपर का पाठ पढ़ें।",
                    "Amazon Polly playback failed. Replay or read the text above.")
                voice.playbackFailed -> t("फ़ोन से आवाज़ नहीं आई। भाषा की आवाज़ जाँचें या पाठ पढ़ें।",
                    "Device playback failed. Check the installed voice or read the text.")
                options.gnaniStt -> t("Gnani के लिए आवाज़ नहीं मिली। माइक और इंटरनेट जाँचें या जवाब लिखें।",
                    "Gnani recognition failed. Check the microphone and connection or type a reply.")
                else -> t("फ़ोन पर आवाज़ की पहचान नहीं हो सकी। माइक और भाषा जाँचें या जवाब लिखें।",
                    "Device recognition failed. Check the microphone and language or type a reply.")
            }
            Text(reason, Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                color = Rust, fontSize = 17.sp, lineHeight = 24.sp)
        }
    }
    if (error.isNotBlank() && text.isNotBlank() && !busy && !stale && !done) {
        // The failed turn saved nothing: the same words can go again once the model answers.
        Action(t("फिर से भेजें", "Send again")) { send(text) }
    }
    if (!done) ReplyControls()
    if (voice.partial.isNotBlank()) {
        Copy(voice.partial, Teal)
    } else if (lastWords.isNotBlank()) {
        var expanded by remember(lastWords) { mutableStateOf(false) }
        var overflows by remember(lastWords) { mutableStateOf(false) }
        val toggle = if (overflows || expanded) Modifier.heightIn(min = 48.dp).clickable(
            onClickLabel = if (expanded) t("कम दिखाएँ", "Show less") else t("पूरा जवाब", "Show full answer")
        ) { expanded = !expanded } else Modifier
        Text(t("माँ", "Mother") + " · " + lastWords, full.then(toggle), color = Ink,
            fontSize = 17.sp, lineHeight = 24.sp, maxLines = if (expanded) Int.MAX_VALUE else 2,
            overflow = TextOverflow.Ellipsis,
            onTextLayout = { if (!expanded) overflows = it.hasVisualOverflow })
    }
    val (pending, resolved) = turn.rows("understood").partition { it.str("status") == "PENDING" }
    if (pending.isNotEmpty()) {
        Column(full, verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Copy(t("माँ से पूछकर हर बात की पुष्टि करें।", "Check each finding with the mother.") +
                " · " + pending.size, Rust)
            pending.forEach { finding -> Finding(finding, pending = true) }
        }
    }
    Action(if (done) t("जाँच शुरू करें", "Start exam") else t("सीधे जाँच करें", "Continue to exam"),
        secondary = !done) { beginExam() }
    if (resolved.isNotEmpty()) {
        var open by remember(id) { mutableStateOf(false) }
        TextButton(onClick = { open = !open }, modifier = full) {
            Copy(if (open) t("जाँची हुई बातें छिपाएँ", "Hide reviewed findings")
                else t("जाँची हुई बातें देखें", "Show reviewed findings") + " · " + resolved.size)
        }
        if (open) resolved.forEach { Finding(it, pending = false) }
    }
}

@Composable
private fun Session.ReplyControls() {
    val focus = LocalFocusManager.current
    val mic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { allowed ->
        if (allowed && page == Page.TALK && !busy && !turn.optBoolean("done")) {
            handsFree = true
            voice.listen(hi, ::send)
        } else {
            handsFree = false
            voice.stop()
            voice.failed = true
        }
    }
    Column(full, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        val listening = voice.listening
        Button(onClick = {
            focus.clearFocus()
            if (listening) {
                handsFree = false
                voice.stop()
            } else {
                // Cut playback before the permission dialog to preserve the correct offset.
                if (voice.speaking) voice.silence(true)
                mic.launch(Manifest.permission.RECORD_AUDIO)
            }
        }, enabled = !busy && text.isBlank(), modifier = full.heightIn(min = 76.dp), shape = round,
            colors = ButtonDefaults.buttonColors(containerColor = if (listening) Rust else Teal,
                contentColor = Color.White)) {
            MicMark(listening)
            Spacer(Modifier.width(12.dp))
            Text(when {
                listening -> t("सुन रही हूँ · रोकें", "Listening · Stop")
                voice.speaking -> t("बीच में बोलें", "Interrupt and speak")
                else -> t("बोलें", "Speak")
            }, fontSize = 21.sp, fontWeight = FontWeight.Bold)
        }
        Row(full, verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(text, { typeReply(it) },
                modifier = Modifier.weight(1f).onFocusChanged {
                    if (it.isFocused) { handsFree = false; voice.stop() }
                },
                enabled = !busy, shape = round, label = { Text(t("या जवाब लिखें", "Or type a reply")) },
                textStyle = LocalTextStyle.current.copy(fontSize = 19.sp, lineHeight = 26.sp),
                maxLines = 3)
            TextButton(enabled = !busy && text.isNotBlank(), onClick = {
                focus.clearFocus()
                send(text)
            }, modifier = Modifier.heightIn(min = 56.dp)) {
                Text(t("भेजें", "Send"), fontSize = 18.sp, fontWeight = FontWeight.Bold)
            }
        }
        if ((turn.length() == 0 || error.isNotBlank()) && !busy && !stale) {
            Action(t("बातचीत फिर से लोड करें", "Reload conversation"), secondary = true) { reload() }
        }
    }
}

@Composable
private fun MicMark(listening: Boolean) {
    val color = LocalContentColor.current
    Canvas(Modifier.size(28.dp)) {
        val u = size.width / 28
        if (listening) {
            drawRoundRect(color, Offset(5*u, 5*u), Size(18*u, 18*u), CornerRadius(3*u))
        } else {
            drawRoundRect(color, Offset(10*u, 2*u), Size(8*u, 14*u), CornerRadius(4*u))
            drawArc(color, 0f, 180f, false, Offset(6*u, 4*u), Size(16*u, 16*u),
                style = Stroke(width = 2*u, cap = StrokeCap.Round))
            drawLine(color, Offset(14*u, 20*u), Offset(14*u, 25*u), 2*u)
            drawLine(color, Offset(10*u, 25*u), Offset(18*u, 25*u), 2*u, StrokeCap.Round)
        }
    }
}

@Composable
private fun Session.Finding(fact: Obj, pending: Boolean) {
    val description = label(fact.str("fact")) + " · " + pretty(fact.str("value"))
    val status = when (fact.str("status")) {
        "CONFIRMED" -> t("पुष्ट", "Confirmed")
        "DENIED" -> t("अस्वीकृत", "Denied")
        else -> t("पुष्टि बाकी", "Pending")
    }
    Panel {
        Text("$description · $status", color = if (pending) Rust else Ink,
            fontWeight = FontWeight.Bold, fontSize = 17.sp, lineHeight = 25.sp)
        val quote = fact.str("quote")
        if (quote.isNotBlank()) Copy("“$quote”")
        if (pending) Row(full, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val confirm = t("सही है", "Confirm")
            val dismiss = t("गलत है", "Dismiss")
            Action(confirm, mod = Modifier.weight(1f).semantics {
                contentDescription = "$confirm · $description"
            }) { decide(fact, true) }
            Action(dismiss, secondary = true, mod = Modifier.weight(1f).semantics {
                contentDescription = "$dismiss · $description"
            }) { decide(fact, false) }
        }
    }
}
