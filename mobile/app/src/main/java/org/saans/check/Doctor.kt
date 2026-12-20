package org.saans.check

import android.app.DatePickerDialog
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.ui.Modifier
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import kotlinx.coroutines.delay
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.unit.dp

private val diagnosis = mapOf(
    "PNEUMONIA" to ("निमोनिया" to "Pneumonia"),
    "SEVERE_PNEUMONIA" to ("गंभीर निमोनिया" to "Severe pneumonia"),
    "BRONCHIOLITIS" to ("ब्रोंकियोलाइटिस" to "Bronchiolitis"),
    "ASTHMA_WHEEZE" to ("दमा / घरघराहट" to "Asthma / wheeze"),
    "TB_SUSPECTED" to ("टीबी का संदेह" to "Suspected TB"),
    "URTI_COLD" to ("सर्दी / ज़ुकाम" to "URTI / cold"),
    "OTHER" to ("अन्य" to "Other")
)
private val disposition = mapOf(
    "ADMITTED" to ("भर्ती" to "Admitted"),
    "TREATED_SENT_HOME" to ("इलाज के बाद घर" to "Treated and sent home"),
    "REFERRED_HIGHER" to ("बड़े अस्पताल भेजा" to "Referred to higher centre"),
    "LEFT_AGAINST_ADVICE" to ("सलाह के विरुद्ध गए" to "Left against advice"),
    "OTHER" to ("अन्य" to "Other")
)

internal fun Session.patient(v: Obj) = name(v.obj("display"),"childName").ifBlank { t("जाँच #","Visit #") + v.str("visitId").takeLast(6) } +
    " · "+v.str("ageMonths")+t(" महीने"," months")

internal fun Session.caseRef(v: Obj) =
    listOf(v.obj("display").str("fromFacilityName"), "#"+v.str("visitId").takeLast(6))
        .filter { it.isNotBlank() }.joinToString(" · ")

private fun Obj.arrivalRecorded(): Boolean {
    val referral = obj("referral")
    return referral.str("receivedAt").isNotBlank() ||
        referral.str("status") in setOf("RECEIVED","ARRIVED")
}

private fun Obj.awaitingArrival() = obj("moReview").length()==0 && !arrivalRecorded() &&
    obj("referral").str("status") in setOf("SENT","NOT_ARRIVED")

private fun Session.stage(v: Obj) = when {
    v.obj("moReview").length()>0 -> t("समीक्षा पूरी","Reviewed")
    v.arrivalRecorded() -> t("पहुँच गए · समीक्षा बाकी","Arrived · awaiting review")
    v.obj("referral").str("status")=="NOT_ARRIVED" -> t("नहीं पहुँचे","Not arrived")
    v.awaitingArrival() -> t("पहुँच की पुष्टि बाकी","Arrival unconfirmed")
    else -> t("स्थिति उपलब्ध नहीं","Status unavailable")
}

// One clock for all cards. Status changes only when the board is refreshed or an arrival is saved.
@Composable private fun referralClock(): Instant {
    val now by produceState(Instant.now()) {
        while (true) {
            delay(60_000L)
            value = Instant.now()
        }
    }
    return now
}

@Composable private fun Session.ArrivalStatus(row: Obj, now: Instant) {
    val waiting = row.awaitingArrival()
    Copy(stage(row), if (waiting) Rust else Teal)
    if (!waiting) return
    val stamp = row.obj("referral").str("referredAt")
    val sent = remember(stamp) { runCatching { OffsetDateTime.parse(stamp).toInstant() }.getOrNull() }
    // Missing timestamps or clock skew must never produce a fabricated wait.
    if (sent == null || sent > now) return
    val minutes = Duration.between(sent, now).toMinutes()
    val elapsed = when {
        minutes == 0L -> t("एक मिनट से कम","<1 min")
        minutes < 60 -> t("$minutes मिनट","$minutes min")
        else -> t("${minutes/60} घंटे ${minutes%60} मिनट","${minutes/60} h ${minutes%60} min")
    }
    Copy(t("रेफ़रल के बाद से","Since referral")+" · "+elapsed)
}

@Composable internal fun Session.ConfirmRecord(
    title: String, row: Obj, detail: String, cancel: () -> Unit, confirm: () -> Unit
) {
    AlertDialog(
        onDismissRequest=cancel,
        title={Copy(title)},
        text={
            Column(Modifier.verticalScroll(rememberScrollState()),verticalArrangement=Arrangement.spacedBy(12.dp)) {
                Copy(patient(row))
                Copy(caseRef(row))
                Copy(detail,Teal)
                Copy(t("सेव करने के बाद इसे ऐप में नहीं बदल सकेंगे।","You cannot edit this in the app after saving."))
            }
        },
        confirmButton={ TextButton(enabled=!busy,onClick=confirm) { Copy(t("सेव करें","Save")) } },
        dismissButton={ TextButton(onClick=cancel) { Copy(t("वापस","Go back")) } }
    )
}

@Composable fun Session.Board() {
    val today = indiaToday()
    fun loadDate(date: LocalDate) {
        if (busy || date>indiaToday() || page != Page.BOARD) return
        boardDate=date
        board=null
        refresh()
    }
    Action(t("ज़िले के आँकड़े","District analytics"),secondary=true) { loadDistrict(districtDays) }
    Heading(t("रेफ़रल","Referrals"))
    Row(full,horizontalArrangement=Arrangement.SpaceBetween) {
        TextButton(enabled=!busy,onClick={loadDate(boardDate.minusDays(1))}) { Text(t("पिछला","Prev")) }
        TextButton(enabled=!busy,onClick={
            val picker = DatePickerDialog(activity, { _, year, month, day ->
                loadDate(LocalDate.of(year,month+1,day))
            },boardDate.year,boardDate.monthValue-1,boardDate.dayOfMonth)
            picker.datePicker.maxDate = today.plusDays(1).atStartOfDay(ZoneId.systemDefault())
                .toInstant().toEpochMilli()-1
            picker.show()
        }) { Copy(boardDate.toString()) }
        TextButton(enabled=!busy && boardDate<today,onClick={loadDate(boardDate.plusDays(1))}) {
            Text(t("अगला","Next"))
        }
    }
    if (boardDate!=today) TextButton(enabled=!busy,onClick={loadDate(today)}) { Copy(t("आज पर लौटें","Return to today")) }
    Action(t("ताज़ा करें","Refresh"),secondary=true) { refresh() }
    val entries = board ?: return
    val pending = entries.count { it.obj("moReview").length()==0 }
    if (entries.isEmpty()) {
        Copy(t("कोई रेफ़रल नहीं।","No referrals for this date."))
        return
    }
    val waiting = entries.count { it.awaitingArrival() }
    val now = referralClock()
    Copy(t("पहुँच की पुष्टि बाकी","Arrival unconfirmed")+" · "+waiting+" / "+entries.size,
        if (waiting>0) Rust else Ink)
    Copy(t("समीक्षा बाकी","Outstanding reviews")+" · "+pending+" / "+entries.size)
    entries.sortedBy { it.obj("moReview").length() }.forEach { row ->
        Panel {
            Heading(patient(row))
            Copy(caseRef(row))
            Copy(risk(row))
            ArrivalStatus(row, now)
            Action(t("विवरण देखें","Open referral"),secondary=row.obj("moReview").length()>0) {
                openReferral(row)
            }
        }
    }
}

@Composable fun Session.Choice(title: String, options: Map<String,Pair<String,String>>,
                                      selected: String, choose: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    val current = options[selected]
    Box {
        Action(current?.let { title+" · "+t(it.first,it.second) } ?: title,secondary=true) { open=true }
        DropdownMenu(expanded=open,onDismissRequest={open=false}) {
            options.forEach { (key,label) ->
                DropdownMenuItem(text={Copy(t(label.first,label.second))},
                    onClick={choose(key);open=false}, modifier=full.heightIn(min=54.dp))
            }
        }
    }
}

internal data class Handover(val reasons: List<String>, val note: String)

private const val DISAGREEMENT_SUFFIX =
    "MedGemma's opinion differs from the protocol class; protocol class stands."

// Both the printed slip and the doctor screen show the reasons separately.
// Only remove the exact template block. Preserve unknown notes and the saved visit.
internal fun Session.handover(): Handover {
    val rules = visit.obj("rules").rows("firedRules")
    val english = rules.map { it.str("reasonEn") }
    val reasons = rules.map { it.str(t("reasonHi","reasonEn")).ifBlank { it.str("reasonEn") } }
        .filter { it.isNotBlank() }
    val assessment = visit.obj("assessment")
    var note = if (assessment.hasVerifiedSlip()) assessment.str("moNote") else ""
    if (note.isBlank() && assessment.str("slipStatus") == "failed") {
        note = t("डॉक्टर नोट नहीं बन सका: ", "The MO note could not be written: ") + assessment.str("slipError")
    }
    if (rules.isNotEmpty() && reasons.size == rules.size && english.all { it.isNotBlank() }) {
        val block = ". Rules fired: " + english.joinToString("; ") + ". History: "
        note = note.replaceFirst(block, ". History: ")
    }
    if (note.endsWith(DISAGREEMENT_SUFFIX)) {
        note = note.removeSuffix(DISAGREEMENT_SUFFIX) + t(
            "सहायक राय अलग है। प्रोटोकॉल का नतीजा लागू है।",
            "The advisory opinion differs. The protocol result stands."
        )
    }
    return Handover(reasons.distinct(), note)
}

@Composable private fun Session.ReferralDetail() {
    val findings = visit.obj("findings")
    fun measured(field: String, unit: String) =
        findings.obj(field).str("value").let { if (it.isBlank()) "—" else it+unit }
    Panel {
        Heading(risk(visit))
        Copy(t("साँस प्रति मिनट","Breaths/min")+" · "+measured("breathRate",""))
        Copy("SpO₂ · "+measured("spo2","%"))
        Copy(t("तापमान","Temperature")+" · "+measured("tempC"," °C"))
        Copy(t("वज़न","Weight")+" · "+measured("weightKg",t(" किलो"," kg")))
        val (reasons, note) = handover()
        reasons.forEach { Copy(it) }
        if (note.isNotBlank()) {
            HorizontalDivider()
            Copy(t("डॉक्टर के लिए नोट","Referral note"),Teal)
            Copy(note)
        }
    }
}

@Composable fun Session.Doctor() {
    var dx by remember(id) { mutableStateOf("") }
    var outcome by remember(id) { mutableStateOf("") }
    var note by remember(id) { mutableStateOf("") }
    var confirming by remember(id) { mutableStateOf(false) }
    var discard by remember(id) { mutableStateOf(false) }
    val draft = dx.isNotEmpty() || outcome.isNotEmpty() || note.isNotBlank()
    fun back() {
        if (draft) discard=true else go(Page.BOARD)
    }
    BackHandler(enabled=draft && !busy) { back() }
    if (discard) AlertDialog(
        onDismissRequest={discard=false},
        title={Copy(t("अधूरी समीक्षा हटाएँ?","Discard unsaved review?"))},
        confirmButton={TextButton(onClick={go(Page.BOARD)}) { Copy(t("हटाएँ","Discard"),Rust) }},
        dismissButton={TextButton(onClick={discard=false}) { Copy(t("जारी रखें","Keep editing")) }}
    )
    Heading(patient(visit))
    Copy(caseRef(visit))
    ArrivalStatus(visit, referralClock())
    val review = visit.obj("moReview")
    val arrived = visit.arrivalRecorded()
    if (visit.awaitingArrival()) {
        Action(t("बच्चा पहुँच गया","Mark received")) { confirming=true }
        if (confirming) ConfirmRecord(
            t("बच्चे के पहुँचने की पुष्टि करें","Confirm arrival"),visit,
            visit.obj("display").str("toFacilityName"),{confirming=false}
        ) { confirming=false; updateDoctor(null) }
    }
    ReferralDetail()
    if (review.length()>0) {
        Panel(Mint) {
            Copy(t("दर्ज समीक्षा","Saved review"))
            diagnosis[review.str("diagnosis")]?.let { Copy(t(it.first,it.second)) }
            disposition[review.str("disposition")]?.let { Copy(t(it.first,it.second)) }
            review.str("note").takeIf { it.isNotBlank() }?.let { Copy(it) }
        }
    } else if (arrived) {
        Choice(t("निदान","Diagnosis"),diagnosis,dx) { dx=it }
        Choice(t("निर्णय","Disposition"),disposition,outcome) { outcome=it }
        Input(t("नोट (वैकल्पिक)","Note (optional)"),note) { note=it }
        Action(t("समीक्षा भेजें","Submit review"),dx in diagnosis && outcome in disposition) { confirming=true }
        if (confirming) {
            val summary = listOf(diagnosis.getValue(dx),disposition.getValue(outcome))
                .joinToString("\n") { t(it.first,it.second) }
            ConfirmRecord(t("समीक्षा सेव करें?","Save review?"),visit,
                (summary+"\n"+note.trim()).trim(),{confirming=false}) {
                confirming=false
                updateDoctor(json("diagnosis" to dx,"disposition" to outcome,"note" to note.trim()))
            }
        }
    }
    TextButton(onClick={back()},enabled=!busy) { Copy(t("वापस","Back to board")) }
}
