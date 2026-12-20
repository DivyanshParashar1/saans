package org.saans.check

import android.os.SystemClock
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.*
import kotlinx.coroutines.delay

@Composable fun Session.Exam() {
    val field = examFields[index]
    val numeric = field in listOf("breath_rate","spo2","temp_c","weight_kg","cough_days")
    if (!editing) {
        Copy(t("सवाल","Question")+"   ${index+1} / ${examFields.size}",Teal)
    }
    Heading(label(field))
    if (field in missing && serverAnswer(field).isNotBlank() && field in changes) {
        Copy(t("सर्वर पर","On server")+" · "+pretty(serverAnswer(field)),Rust)
        Copy(t("इस फ़ोन पर","On this phone")+" · "+pretty(value(field)))
    }
    if (numeric) NumberEntry(field) else {
        ExamPictures(field)
        val current = value(field)
        if (current.isNotBlank()) Copy(t("दर्ज जवाब","Recorded answer")+" · "+pretty(current))
        val source = if (field in caregiverFields) "CAREGIVER_ANSWER" else "WORKER_OBSERVED"
        Action(t("हाँ","Yes")) { answer(field,true,source) }
        Action(t("नहीं","No"),secondary=true) { answer(field,false,source) }
    }
    Row(full,horizontalArrangement=Arrangement.SpaceBetween) {
        if (index>0 && !editing) TextButton(enabled=!busy,onClick={index--}) { Copy(t("पीछे","Back")) }
        TextButton(enabled=!busy,onClick={go(Page.REVIEW)}) { Copy(t("समीक्षा","Review")) }
        if (!editing && index<examFields.lastIndex) TextButton(enabled=!busy,onClick={index++}) { Copy(t("छोड़ें","Skip")) }
    }
}

// Only input-format constraints shared with the API. Assessment remains server-side.
private fun Session.measurementProblem(field: String, number: Number?): String? = when {
    number == null || !number.toDouble().isFinite() || number.toDouble() < 0 ->
        t("सही संख्या लिखें।", "Enter a valid number.")
    field == "spo2" && number.toDouble() > 100 ->
        t("ऑक्सीजन 0 से 100 प्रतिशत के बीच लिखें।", "Enter oxygen saturation from 0 to 100%.")
    field == "weight_kg" && number.toDouble() == 0.0 ->
        t("वज़न शून्य से ज़्यादा होना चाहिए।", "Weight must be greater than zero.")
    else -> null
}

@Composable private fun Session.NumberEntry(field: String) {
    val decimal = field=="weight_kg" || field=="temp_c"
    var input by remember { mutableStateOf(value(field)) }
    var deadline by remember { mutableLongStateOf(0L) }
    var seconds by remember { mutableIntStateOf(60) }
    var count by remember { mutableIntStateOf(0) }
    var counted by remember { mutableStateOf(false) }
    var startedIn by remember { mutableIntStateOf(backgroundCount) }
    var interrupted by remember { mutableStateOf(false) }
    val view = LocalView.current
    val active = deadline!=0L
    DisposableEffect(view,active) {
        val previous = view.keepScreenOn
        if (active) view.keepScreenOn=true
        onDispose { if (active) view.keepScreenOn=previous }
    }
    LaunchedEffect(deadline,backgroundCount) {
        val end = deadline
        if (end==0L) return@LaunchedEffect
        // A backgrounded activity can resume after the deadline without a recomposition.
        // Check the session generation on every wake and again before accepting a count.
        while (deadline==end && startedIn==backgroundCount) {
            val left = end - SystemClock.elapsedRealtime()
            if (left<=0) break
            seconds=((left+999)/1000).toInt()
            delay(minOf(100L,left))
        }
        if (deadline!=end) return@LaunchedEffect
        if (startedIn!=backgroundCount || !view.hasWindowFocus()) {
            count=0
            interrupted=true
        } else {
            input=count.toString()
            counted=true
        }
        deadline=0L
    }
    if (!active) ExamPictures(field)
    if (field=="breath_rate") {
        Panel(Mint) {
            if (active) {
                Heading("$seconds s  ·  $count "+t("साँसें","breaths"))
                Action(t("हर साँस पर दबाएँ","Tap for each breath"),mod=full.heightIn(min=118.dp)) {
                    if (startedIn==backgroundCount && view.hasWindowFocus() && SystemClock.elapsedRealtime()<deadline) count++
                }
                TextButton(onClick={ deadline=0L; count=0 }) { Copy(t("रद्द करें","Cancel")) }
            } else {
                if (interrupted) Copy(t("गिनती बीच में रुक गई। पूरे 60 सेकंड फिर से गिनें।",
                    "Count interrupted. Start a new 60-second count."), Rust)
                if (counted) Copy(t("गिनती पूरी हुई","Count complete")+" · $count")
                Copy(t("एक मिनट तक हर साँस पर एक बार दबाएँ।","Tap once per breath for a full minute."))
                Action(if (counted || interrupted) t("फिर से गिनें","Count again") else t("60 सेकंड शुरू करें","Start 60 seconds"),
                    secondary=counted) {
                    startedIn=backgroundCount
                    interrupted=false
                    input=""
                    counted=false
                    count=0; seconds=60; deadline=SystemClock.elapsedRealtime()+60000
                }
            }
        }
    }
    if (!active) {
        Input(label(field), input, if (decimal) KeyboardType.Decimal else KeyboardType.Number) {
            input=it.trim().replace(',','.').map { c -> c.digitToIntOrNull()?.digitToChar() ?: c }.joinToString("")
            counted=false
        }
        val number: Number? = when {
            decimal && input.matches(Regex("[0-9]+([.][0-9]+)?")) -> input.toDoubleOrNull()?.takeIf { it.isFinite() }
            !decimal && input.matches(Regex("[0-9]+")) -> input.toIntOrNull()
            else -> null
        }
        val problem = if (number == null && !decimal)
            t("पूरी संख्या लिखें।", "Enter a whole number.") else measurementProblem(field, number)
        if (input.isNotBlank() && problem != null) Copy(problem, Rust)
        Action(t("सेव करें","Save answer"), problem == null, field=="breath_rate" && !counted) {
            val source = when {
                counted -> "COUNTED"
                field in caregiverFields -> "CAREGIVER_ANSWER"
                else -> "MANUAL"
            }
            answer(field,requireNotNull(number),source)
        }
    }
}

@Composable fun Session.Review() {
    var confirmDiscard by remember { mutableStateOf(false) }
    if (confirmDiscard) AlertDialog(
        onDismissRequest={confirmDiscard=false},
        title={Copy(t("फ़ोन से अधूरी जाँच हटाएँ?","Discard this phone draft?"))},
        text={Copy(t("बिना भेजे जवाब मिट जाएँगे। सर्वर का रिकॉर्ड नहीं बदलेगा।",
            "Unsynced answers will be lost. The server record stays unchanged."))},
        confirmButton={TextButton(onClick={discardDraft()}) { Copy(t("हटाएँ","Discard"),Rust) }},
        dismissButton={TextButton(onClick={confirmDiscard=false}) { Copy(t("रखें","Keep")) }}
    )
    Heading(t("जाँच की समीक्षा","Review findings"))
    if (text.isNotBlank()) UnsentReply()
    val unanswered = (missing + fields.filter { field ->
        val saved = value(field)
        saved.isBlank() || (field in setOf("spo2", "weight_kg") &&
            measurementProblem(field, saved.toDoubleOrNull()) != null)
    }).distinct()
    if (unanswered.isNotEmpty()) Panel(Color(0xFFFFE7DC)) {
        Copy(t("जवाब बाकी हैं","Answers needed")+" · "+unanswered.size,Rust)
        unanswered.forEach { f -> Action(label(f),secondary=true) { edit(f) } }
    }
    Copy(t("हर जवाब जाँचें। बदलने के लिए उस पर दबाएँ। नतीजे के लिए इंटरनेट चाहिए।",
        "Check each answer. Tap a row to correct it. Connect to get the result."))
    Panel {
        fields.forEach { f ->
            TextButton(onClick={edit(f)},enabled=!busy,modifier=full.heightIn(min=50.dp)) {
                Column(Modifier.weight(1f).padding(end=8.dp)) {
                    Text(label(f),fontSize=17.sp,color=Ink)
                    val source = (changes[f] ?: recorded(f)).str("source")
                    if (source == "AGENT_SUGGESTED_CONFIRMED") {
                        Text(t("दीदी की बातचीत से पुष्टि हुई", "Confirmed during Didi intake"),
                            fontSize=15.sp, lineHeight=21.sp, color=Teal)
                    }
                }
                Text(pretty(value(f)),fontSize=18.sp,color=Teal)
            }
            HorizontalDivider()
        }
    }
    Action(t("भेजें और नतीजा देखें","Sync and assess"),enabled=unanswered.isEmpty() && text.isBlank()) { assess() }
    TextButton(enabled=!busy,onClick={confirmDiscard=true}) { Copy(t("ड्राफ़्ट हटाएँ","Discard draft"),Rust) }
}

private val escalationHindi = mapOf(
    "DISCUSS_WITH_MO" to "चिकित्सा अधिकारी से बात करें।",
    "RECHECK_BREATH_COUNT" to "साँस दोबारा गिनें।",
    "RECHECK_SPO2" to "SpO₂ दोबारा नापें।",
    "INCONSISTENT_ANSWERS" to "कुछ जवाब मेल नहीं खाते। दोबारा पूछें।",
    "HISTORY_RISK" to "बच्चे के पुराने रिकॉर्ड पर ध्यान दें।"
)

@Composable fun Session.Result() {
    val assessment = visit.obj("assessment")
    val rules = visit.obj("rules")
    val riskClass = rules.str("riskClass")
    if (visit.str("status") == "ABANDONED") {
        if (hasUnsentData) TerminalConflict()
        if (!hasUnsentData) {
            Copy(t("यह जाँच रद्द हो गई है।", "This visit was abandoned."), Rust)
            Action(t("वापस जाएँ", "Back")) { leaveResult() }
        }
        return
    }
    if (riskClass.isBlank() || assessment.length() == 0) {
        if (hasUnsentData) TerminalConflict()
        Copy(t("इस जाँच का पूरा नतीजा उपलब्ध नहीं है।", "The full result is unavailable for this visit."), Rust)
        Action(t("फिर से लोड करें", "Reload visit")) { renewLink() }
        if (!hasUnsentData) Action(t("वापस जाएँ", "Back"), secondary = true) { leaveResult() }
        return
    }

    val color = when (riskClass) {
        "REFER_NOW", "REFER_URGENT", "REFER_EVAL" -> Color(0xFFFFDFD2)
        "TREAT" -> Color(0xFFFFEBBC)
        "HOME_CARE" -> Mint
        else -> Color(0xFFE8EBEF)
    }
    val follow = visit.obj("followUp")
    val destination = visit.obj("display").str("toFacilityName")
    Panel(color) {
        Text(t("प्रोटोकॉल का नतीजा", "Protocol result") + " · " + visit.str("visitDate"),
            color = Ink, fontSize = 16.sp)
        Heading(risk(visit))
        if (visit.str("referralRouting") == "UNRESOLVED") {
            Copy(routingWarning(), Rust)
        }
        if (destination.isNotBlank()) {
            Text(t("रेफ़रल केंद्र", "Referral centre") + " · " + destination,
                fontWeight = FontWeight.Bold, fontSize = 21.sp, lineHeight = 29.sp, color = Ink)
        }
        if (follow.str("doneAt").isNotBlank()) {
            Copy(t("फ़ॉलो-अप पूरा हुआ", "Follow-up completed") + " · " + follow.str("doneAt").take(10))
        } else if (follow.str("dueDate").isNotBlank()) {
            Copy(t("अगली जाँच", "Follow-up due") + " · " + follow.str("dueDate"))
        }
        Text(t("अंतिम निर्णय स्वास्थ्यकर्मी या डॉक्टर लें।",
            "The health worker or doctor makes the final decision."), color = Ink, fontSize = 16.sp)
    }

    // Keep warnings above the explanation and all actions.
    val flags = assessment.rows("escalations")
    val caution = rules.str("cautionReason")
    val disagrees = !assessment.obj("clinicalOpinion").optBoolean("consistentWithRules", true)
    if (flags.isNotEmpty() || rules.optBoolean("discussWithMo") || caution.isNotBlank() || disagrees) {
        Panel(Color(0xFFFFE8B4)) {
            Text(t("ध्यान दें", "Please check"), color = Rust, fontSize = 20.sp, fontWeight = FontWeight.Bold,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            if (rules.optBoolean("discussWithMo") && flags.none { it.str("code") == "DISCUSS_WITH_MO" }) {
                Copy(t("चिकित्सा अधिकारी से बात करें।", "Discuss this case with the medical officer."), Rust)
            }
            if (caution.isNotBlank() && flags.none { it.str("reasonEn") == caution }) Copy(caution)
            flags.forEach { flag ->
                if (hi) escalationHindi[flag.str("code")]?.let { Copy(it, Rust) }
                Copy(flag.str("reasonEn").ifBlank { flag.str("code") })
            }
            if (disagrees) Copy(t("सलाह और प्रोटोकॉल का नतीजा अलग हैं। ऊपर दिया प्रोटोकॉल का नतीजा लागू है।",
                "The advisory opinion differs. The protocol result above stands."), Rust)
        }
    }

    if (hasUnsentData) {
        TerminalConflict()
        return
    }
    val reason = resultReason(rules)
    if (reason.isNotBlank()) Panel {
        Heading(t("लागू नियम", "Protocol rules that fired"))
        Copy(reason)
    }
    val slipOk = assessment.hasVerifiedSlip()
    SlipStatus(assessment)
    ClinicalStatus(assessment)
    Action(t("माँ को दिखाएँ", "Show to mother"), enabled = slipOk) { go(Page.MOTHER) }
    Action(t("पर्ची और क्यूआर कोड", "Slip and QR code"), enabled = slipOk, secondary = true) { go(Page.SLIP) }

    if (visit.str("status") == "ASSESSED") {
        Action(t("जाँच पूरी करें", "Finish visit"), secondary = true) { complete() }
    } else {
        Action(t("वापस जाएँ", "Back"), secondary = true) { leaveResult() }
    }
}

private fun Session.resultReason(rules: Obj): String =
    rules.rows("firedRules").map { rule ->
        rule.str(t("reasonHi", "reasonEn")).ifBlank { rule.str(t("reasonEn", "reasonHi")) }.trim()
    }.filter { it.isNotBlank() }.distinct().joinToString("\n")

/** The model-written explanation, or the slip's failure with a retry. There is never substitute text. */
@Composable
private fun Session.SlipStatus(assessment: Obj) {
    when {
        assessment.str("slipStatus") == "not_applicable" -> Copy(t(
            "यह बच्चा प्रोटोकॉल की उम्र में नहीं है, इसलिए पर्ची नहीं बनी।",
            "This child is outside the protocol age, so no slip is written."), Rust)
        !assessment.hasVerifiedSlip() -> Panel(Color(0xFFFFE7DC)) {
            Text(t("पर्ची नहीं बन सकी", "The slip could not be written"), color = Rust, fontSize = 20.sp,
                fontWeight = FontWeight.Bold, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            Copy(t("ऊपर का नतीजा प्रोटोकॉल के नियमों से है और सही है। समझाने वाला पाठ और परिवार के निर्देश नहीं बने।",
                "The result above comes from the protocol rules and stands. The explanation and family instructions were not written."))
            Copy(assessment.str("slipError"), Rust)
            if (visit.str("status") == "ASSESSED") {
                Action(t("पर्ची फिर से बनाएँ", "Write the slip again"), enabled = !busy) { retrySlip() }
            }
        }
        else -> {
            val explanation = assessment.str("nurseExplanation")
            if (explanation.isNotBlank()) Panel {
                Heading(t("स्पष्टीकरण", "Explanation"))
                Copy(explanation)
            }
            val outputsError = assessment.str("outputsError")
            if (outputsError.isNotBlank()) Panel(Color(0xFFFFE7DC)) {
                Copy(t("परिवार की आवाज़ और क्यूआर पेज नहीं बने।", "Family audio and QR page were not made."), Rust)
                Copy(outputsError)
                Action(t("फिर से बनाएँ", "Make them again"), secondary = true, enabled = !busy) { retrySlip() }
            }
        }
    }
}

/** MedGemma's advisory opinion, straight from SageMaker: shown, or stated as not connected or failed. */
@Composable
private fun Session.ClinicalStatus(assessment: Obj) {
    val opinion = assessment.obj("clinicalOpinion")
    Panel {
        Heading(t("MedGemma सलाह", "MedGemma opinion"))
        when (assessment.str("clinicalStatus")) {
            "ok" -> {
                val blind = opinion.str("predictedRisk").isNotBlank()
                if (blind) Copy(t("प्रोटोकॉल का नतीजा दिखाए बिना किया गया आकलन", "Assessed without the protocol result"), Teal)
                Copy(opinion.str("probableCondition"))
                Copy(opinion.str("reasoning"))
            }
            "failed" -> {
                Copy(t("MedGemma से सलाह नहीं मिली।", "MedGemma did not give an opinion."), Rust)
                Copy(assessment.str("clinicalError"))
            }
            else -> Copy(t("MedGemma अभी जुड़ा नहीं है।", "MedGemma is not connected yet."), Teal)
        }
    }
}
