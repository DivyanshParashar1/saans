package org.saans.check

import androidx.activity.compose.BackHandler
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.graphics.Color

/** A server result cannot be recomputed from this phone's stale, unsent changes. */
@Composable internal fun Session.TerminalConflict() {
    var confirm by remember(id) { mutableStateOf(false) }
    var keep by remember(id) { mutableStateOf(false) }
    BackHandler { if (!busy) keep = true }
    Panel(Color(0xFFFFE7DC)) {
        Heading(t("फ़ोन के जवाब अलग हैं", "Unsynced answers"))
        Copy(if (visit.str("status") == "ABANDONED")
            t("यह जाँच रद्द हो गई है। जवाब भेजना संभव नहीं है।",
                "This visit was abandoned. These answers cannot be sent.")
        else t("सर्वर पर जाँच पूरी हो गई है। नीचे दिए गए जवाब इसमें शामिल हैं या नहीं, जाँचें।",
            "The server has already assessed this visit. Check which answers were included."), Rust)
        Copy(t("अंतर हो तो डॉक्टर को बताएँ। सर्वर का रिकॉर्ड यहाँ नहीं बदल सकता।",
            "Report differences to the doctor. This screen cannot change the server record."))
        changes.keys.sorted().forEach { field ->
            HorizontalDivider()
            Copy(label(field))
            Copy(t("इस फ़ोन पर", "On phone") + " · " + pretty(value(field)), Rust)
            Copy(t("सर्वर पर", "On server") + " · " + pretty(serverAnswer(field)))
        }
        if (text.isNotBlank()) Copy(t("अनभेजा जवाब", "Unsent reply") + " · " + text, Rust)
        Action(t("फ़ोन पर रखें और बाहर जाएँ", "Keep draft and sign out"),
            enabled = snapshotState == SnapshotState.SAVED) { signOut() }
        if (snapshotState == SnapshotState.FAILED) {
            Action(t("फिर सेव करें", "Retry phone save")) { retryConflictSave() }
        }
        Action(t("तुलना हो गई · फ़ोन की कॉपी हटाएँ", "Reviewed · discard local answers"),
            secondary = true) { confirm = true }
    }
    if (confirm) AlertDialog(
        onDismissRequest = { confirm = false },
        title = { Copy(t("अनभेजे जवाब हटाएँ?", "Discard unsent answers?")) },
        text = { Copy(t("ये जवाब फ़ोन से हमेशा के लिए हट जाएँगे। सर्वर का रिकॉर्ड नहीं बदलेगा।",
            "This permanently removes the local answers. The server record stays unchanged.")) },
        confirmButton = { TextButton(enabled = !busy, onClick = { confirm = false; resolveLocalCopy() }) {
            Copy(t("हटाएँ", "Discard"), Rust)
        } },
        dismissButton = { TextButton(onClick = { confirm = false }) { Copy(t("रखें", "Keep")) } }
    )
    if (keep) AlertDialog(
        onDismissRequest = { keep = false },
        title = { Copy(t("फ़ोन के जवाब जाँचें", "Review local answers")) },
        text = { Copy(t("वापस जाने से जवाब नहीं मिटेंगे। जाँच जारी रखें या ड्राफ़्ट रखकर बाहर जाएँ।",
            "Back will not erase these answers. Continue reviewing or save the draft and sign out.")) },
        confirmButton = { TextButton(onClick = { keep = false }) { Copy(t("जारी रखें", "Continue")) } },
        dismissButton = { TextButton(enabled = !busy, onClick = { keep = false; signOut() }) {
            Copy(t("सेव करके बाहर जाएँ", "Save and sign out"))
        } }
    )
}

@Composable internal fun Session.UnsentReply() {
    var discard by remember { mutableStateOf(false) }
    Panel(Color(0xFFFFE7DC)) {
        Copy(t("यह जवाब नहीं भेजा गया। ज़रूरी बातें जाँच में दर्ज करें।",
            "Unsent reply. Record any relevant findings in the exam."), Rust)
        Copy(text)
        Action(t("जवाब देख लिया · हटाएँ", "Reviewed · discard reply"), secondary = true) { discard = true }
    }
    if (discard) AlertDialog(
        onDismissRequest = { discard = false },
        title = { Copy(t("अनभेजा जवाब हटाएँ?", "Discard this unsent reply?")) },
        text = { Copy(t("जाँच के दर्ज जवाब नहीं बदलेंगे।", "Saved exam answers will stay unchanged.")) },
        confirmButton = { TextButton(onClick = { discard = false; discardReply() }) {
            Copy(t("हटाएँ", "Discard"), Rust)
        } },
        dismissButton = { TextButton(onClick = { discard = false }) { Copy(t("रखें", "Keep")) } }
    )
}
