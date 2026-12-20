package org.saans.check

import android.app.DatePickerDialog
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.Checkbox
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.text.input.KeyboardType
import org.json.JSONArray
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter

fun indiaToday(): LocalDate = LocalDate.now(ZoneId.of("Asia/Kolkata"))

// Keep completed IDs when a later registration call fails, so retry resumes at that step.
class Registration(caregiver: Obj? = null, child: Obj? = null, val consentOnly: Boolean = false) {
    internal val retrySlots = mutableSetOf<String>()
    @Volatile var caregiver: Obj? = caregiver
    @Volatile var child: Obj? = child
    @Volatile var consent: String? = null
}

private val relations = mapOf(
    "MOTHER" to ("माँ" to "Mother"),
    "FATHER" to ("पिता" to "Father"),
    "GRANDMOTHER" to ("दादी / नानी" to "Grandmother"),
    "OTHER" to ("अन्य" to "Other")
)
private val sexes = mapOf("F" to ("लड़की" to "Girl"), "M" to ("लड़का" to "Boy"), "OTHER" to ("अन्य" to "Other"))
private val methods = mapOf(
    "VOICE_PICTURE" to ("बोलकर / चित्र दिखाकर" to "Spoken / picture shown"),
    "THUMBPRINT" to ("अंगूठे का निशान" to "Thumbprint"),
    "SIGNATURE" to ("हस्ताक्षर" to "Signature")
)
private val conditions = mapOf(
    "premature" to ("समय से पहले जन्म" to "Premature birth"),
    "heart_disease" to ("दिल की बीमारी" to "Heart disease"),
    "previous_pneumonia_admission" to ("निमोनिया के लिए पहले भर्ती" to "Prior pneumonia admission"),
    "severe_malnutrition_history" to ("पहले गंभीर कुपोषण" to "Previous severe malnutrition")
)
private val shortDate = DateTimeFormatter.ofPattern("dd-MM-uuuu")
private fun displayDate(raw: String) = runCatching { LocalDate.parse(raw).format(shortDate) }.getOrDefault(raw)

@Composable private fun Session.Tick(label: String, selected: Boolean, enabled: Boolean = true, set: (Boolean) -> Unit) {
    Row(full.heightIn(min = 52.dp).toggleable(selected, enabled && !busy, Role.Checkbox, set),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Checkbox(checked = selected, onCheckedChange = null, enabled = enabled && !busy)
        Copy(label)
    }
}

@Composable fun Session.Conditions(c: Obj) {
    c.rows("conditions").forEach { item ->
        val code = item.str("code")
        val title = conditions[code]?.let { t(it.first,it.second) } ?: code.replace('_',' ')
        Copy(t("इतिहास","History")+" · "+title, Rust)
    }
}

private enum class Step { FAMILY, CHILD, CONSENT }

@Composable fun Session.Register() = key(registration) {
    val record = registration
    val adult = record.caregiver
    val savedChild = record.child
    var step by remember {
        mutableStateOf(when { savedChild != null -> Step.CONSENT; adult != null -> Step.CHILD; else -> Step.FAMILY })
    }
    var adultName by remember { mutableStateOf("") }
    var relation by remember { mutableStateOf("") }
    var village by remember { mutableStateOf("") }
    var district by remember { mutableStateOf("") }
    var state by remember { mutableStateOf("") }
    var kidName by remember { mutableStateOf("") }
    var sex by remember { mutableStateOf("") }
    var dob by remember { mutableStateOf<LocalDate?>(null) }
    var estimated by remember { mutableStateOf(false) }
    var reported by remember { mutableStateOf(emptySet<String>()) }

    fun previous() {
        voice.stop()
        error = ""
        when {
            step == Step.CONSENT && savedChild == null -> step = Step.CHILD
            step == Step.CHILD && adult == null -> step = Step.FAMILY
            else -> {
                registration = Registration()
                go(Page.FIND)
            }
        }
    }
    BackHandler { if (!busy) previous() }
    TextButton(enabled = !busy, onClick = ::previous) { Copy(t("‹ वापस","‹ Back")) }
    when (step) {
        Step.FAMILY -> {
            Heading(t("परिवार की जानकारी","Family details"))
            Panel {
                Input(t("परिवार का मोबाइल नंबर","Family phone number"), phone, KeyboardType.Phone) {
                    phone = it.indianDigits(10)
                    children = null
                }
                Input(t("देखभाल करने वाले का नाम","Caregiver name"),adultName) { adultName = it }
                Choice(t("बच्चे से रिश्ता","Relation"),relations,relation) { relation = it }
                Input(t("गाँव (वैकल्पिक)","Village (optional)"),village) { village = it }
                Input(t("ज़िला","District"),district) { district = it }
                Input(t("राज्य","State"),state) { state = it }
            }
            Action(t("बच्चे की जानकारी","Child details"),phone.length == 10 &&
                listOf(adultName,relation,district,state).all { it.isNotBlank() }) { step = Step.CHILD }
        }
        Step.CHILD -> {
            Heading(t("बच्चे की जानकारी","Child details"))
            Copy((adult?.let { name(it) } ?: adultName)+" · "+phone,Teal)
            Panel {
                Input(t("बच्चे का नाम","Child name"),kidName) { kidName = it }
                Choice(t("लिंग","Sex"),sexes,sex) { sex = it }
                Action(t("जन्म तिथि","Date of birth") + (dob?.let { " · "+it.format(shortDate) } ?: ""), secondary = true) {
                    val initial = dob ?: indiaToday()
                    DatePickerDialog(activity, { _, y, m, day ->
                        dob = LocalDate.of(y,m+1,day)
                    }, initial.year,initial.monthValue-1,initial.dayOfMonth).apply {
                        datePicker.maxDate = indiaToday().atStartOfDay(ZoneId.systemDefault()).toInstant().toEpochMilli()
                        show()
                    }
                }
                Tick(t("जन्म तिथि अनुमानित है","Estimated birth date"),estimated) { estimated = it }
            }
            Panel {
                Copy(t("परिवार ने पहले की कौन सी स्थिति बताई?","Which conditions did the family report?"))
                conditions.forEach { (code,labels) ->
                    Tick(t(labels.first,labels.second),code in reported) {
                        reported = if (it) reported + code else reported - code
                    }
                }
            }
            Action(t("सहमति लें","Review consent"), kidName.isNotBlank() && sex.isNotBlank() &&
                dob?.isAfter(indiaToday()) == false) { step = Step.CONSENT }
        }
        Step.CONSENT -> {
            val saved = record.consent != null
            var care by remember { mutableStateOf(false) }
            var training by remember { mutableStateOf(false) }
            var follow by remember { mutableStateOf(false) }
            var method by remember { mutableStateOf("") }
            val script = t(
                "हम बच्चे की साँस की जाँच करेंगे। देखभाल के लिए बच्चे का रिकॉर्ड और आपके जवाब लिखकर रखेंगे। आवाज़ की रिकॉर्डिंग नहीं रखेंगे। आपकी अलग अनुमति से ही हम बाद में फ़ोन करेंगे या पहचान हटाकर जानकारी का इस्तेमाल सिस्टम सुधारने के लिए करेंगे। आप मना कर सकते हैं।",
                "We will check your child’s breathing and keep a care record including your written answers. We will not keep a voice recording. Calling you later and using de-identified information to improve the system are separate choices. You can decline."
            )
            Heading(t("परिवार की सहमति","Caregiver consent"))
            Panel(Mint) {
                Copy((savedChild?.let { name(it) } ?: kidName)+" · "+
                    (savedChild?.let { displayDate(it.str("dateOfBirth")) } ?: dob?.format(shortDate).orEmpty()))
                Copy((adult?.let { name(it) } ?: adultName)+" · "+phone)
            }
            if (!saved) {
                if (record.consentOnly) Copy(t(
                    "नई सहमति पुरानी की जगह लेगी। जिन विकल्पों के लिए अनुमति है, उन्हें फिर से चुनें।",
                    "This replaces the earlier consent. Select every permission the caregiver still grants."),Rust)
                Copy(script)
                Action(if (voice.speaking) t("रोकें","Stop") else t("सुनाएँ","Read aloud"),secondary = true) {
                    if (voice.speaking) voice.stop() else voice.speak(script,hi)
                }
                if (voice.failed) Copy(t("कृपया ऊपर का पाठ पढ़कर सुनाएँ।","Please read the text aloud."),Rust)
                Panel {
                    Tick(t("देखभाल का रिकॉर्ड रखें (ज़रूरी)","Keep a care record (required)"),care) { care = it }
                    Tick(t("फ़ॉलो-अप के लिए फ़ोन करें (वैकल्पिक)","Follow-up call (optional)"),follow) { follow = it }
                    Tick(t("पहचान हटाकर मॉडल प्रशिक्षण (वैकल्पिक)","De-identified model training (optional)"),training) { training = it }
                    Choice(t("सहमति का तरीका","Consent method"),methods,method) { method = it }
                }
            } else Copy(t("सहमति सेव हो गई। जाँच शुरू करें।","Consent saved. Start the visit."))
            Action(if (record.consentOnly) t("सहमति सेव करें","Save consent") else t("जाँच शुरू करें","Start check"),saved || (care && method.isNotBlank())) {
                voice.stop()
                val parent = json("phone" to phone,"name" to adultName.trim(),"relation" to relation,
                    "place" to json("district" to district.trim(),"state" to state.trim(),"village" to village.trim()))
                val kid = json("name" to kidName.trim(),"sex" to sex,"dateOfBirth" to dob.toString(),
                    "dobEstimated" to estimated,"conditions" to JSONArray(reported.sorted().map {
                        json("code" to it,"source" to "CAREGIVER_REPORTED")
                    }))
                val scopes = json("careRecord" to care,"trainingUse" to training,
                    "audioRecording" to false,"followUpContact" to follow)
                submitRegistration(parent,kid,json("version" to "android-consent-v1","scopes" to scopes,
                    "method" to method,"language" to t("hi","en")))
            }
        }
    }
}

@Composable fun Session.History() {
    TextButton(enabled = !busy,onClick = { child = Obj(); go(Page.FIND) }) { Copy(t("‹ वापस","‹ Back")) }
    Heading(name(child))
    Copy(t("जन्म तिथि","Born")+" · "+displayDate(child.str("dateOfBirth")))
    Conditions(child)
    val summary = child.obj("historySummary")
    Copy(t("पिछली जाँचें","Visits")+" · "+summary.optInt("visitCount")+"   "+
        t("भर्ती","Admissions")+" · "+summary.optInt("admissions"),Teal)
    if (history.isEmpty()) Copy(t("कोई जाँच नहीं मिली।","No visits found."))
    history.forEach { v ->
        Panel {
            Copy(displayDate(v.str("visitDate"))+" · "+v.str("visitId").takeLast(6))
            val status = v.str("status")
            if (risk(v).isNotBlank()) Heading(risk(v))
            val diagnosis = v.obj("moReview").str("diagnosis")
            if (diagnosis.isNotBlank()) Copy(t("डॉक्टर का निदान","Doctor’s diagnosis")+" · "+diagnosis.replace('_',' '))
            val follow = v.obj("followUp")
            if (follow.has("outcome")) Copy(t("फ़ॉलो-अप","Follow-up")+" · "+follow.str("outcome").replace('_',' '))
            else if (follow.has("dueDate")) Copy(t("फ़ॉलो-अप की तारीख","Follow-up due")+" · "+displayDate(follow.str("dueDate")))
            when (status) {
                "INTAKE","EXAM","REVIEW" -> Action(t("अधूरी जाँच जारी रखें","Resume unfinished check")) { resumeVisit(v) }
                "ASSESSED","CLOSED" -> Action(t("नतीजा देखें","View result"),secondary = true) { resumeVisit(v) }
                "ABANDONED" -> Copy(t("जाँच बीच में छोड़ी गई","Visit abandoned"))
                else -> Copy(status)
            }
        }
    }
}
