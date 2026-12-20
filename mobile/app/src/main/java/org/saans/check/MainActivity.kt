package org.saans.check

import android.os.Bundle
import kotlinx.coroutines.delay
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.*
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.*
import androidx.compose.ui.unit.*

val Ink = Color(0xFF113E40)
val Teal = Color(0xFF00675F)
val Mint = Color(0xFFDDF3E9)
val Paper = Color(0xFFFAF8F1)
val Rust = Color(0xFF9C321B)
val round = RoundedCornerShape(18.dp)
val full = Modifier.fillMaxWidth()

class MainActivity : ComponentActivity() {
    private lateinit var session: Session
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (!BuildConfig.DEMO_CAPTURE) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        setContent {
            val scope = rememberCoroutineScope()
            session = remember { Session(this,scope,Voice(this)) }
            MaterialTheme(colorScheme = lightColorScheme(primary = Teal, onSurface = Ink,
                surface = Color.White, background = Paper, onBackground = Ink)) { session.Shell() }
        }
    }
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        // Dialogs and notification overlays can hide the counter without stopping the activity.
        if (!hasFocus && ::session.isInitialized) session.backgroundCount++
    }
    override fun onUserInteraction() {
        super.onUserInteraction()
        if (::session.isInitialized) session.onInput()
    }
    override fun onResume() {
        super.onResume()
        if (::session.isInitialized) session.resume()
    }
    override fun onPause() {
        if (::session.isInitialized) session.backgroundCount++
        if (::session.isInitialized) session.pause()
        super.onPause()
    }
    override fun onStop() {
        if (::session.isInitialized) { session.backgroundCount++; session.handsFree = false; session.voice.stop() }
        super.onStop()
    }
    override fun onDestroy() {
        if (::session.isInitialized) session.voice.close()
        super.onDestroy()
    }
}

@Composable fun Heading(text: String) = Text(text, fontSize=27.sp,lineHeight=36.sp,fontWeight=FontWeight.Bold,color=Ink)
@Composable fun Copy(text: String, color: Color = Ink) = Text(text,fontSize=18.sp,lineHeight=27.sp,color=color)
@Composable fun Panel(color: Color = Color.White, content: @Composable ColumnScope.() -> Unit) {
    Column(full.background(color,round).padding(18.dp),verticalArrangement=Arrangement.spacedBy(10.dp),content=content)
}
@Composable fun Session.Action(label: String, enabled: Boolean = true, secondary: Boolean = false,
                               mod: Modifier = full, click: () -> Unit) {
    Button(onClick=click,enabled=enabled && !busy,modifier=mod.heightIn(min=58.dp),
        shape=round, colors=ButtonDefaults.buttonColors(containerColor=if (secondary) Mint else Teal,
            contentColor=if (secondary) Ink else Color.White)) {
        Text(label,fontSize=19.sp,fontWeight=FontWeight.Bold)
    }
}
@Composable fun Session.Input(label: String, value: String, type: KeyboardType = KeyboardType.Text,
                              update: (String) -> Unit) {
    val secret = type == KeyboardType.NumberPassword
    OutlinedTextField(value,update,full,enabled=!busy,label={ Text(label) },shape=round,
        singleLine=type != KeyboardType.Text, keyboardOptions=KeyboardOptions(keyboardType=type),
        textStyle=LocalTextStyle.current.copy(fontSize=21.sp,lineHeight=29.sp),
        visualTransformation=if (secret) PasswordVisualTransformation() else VisualTransformation.None)
}

// These are navigation stages. A nurse may skip conversation or revisit an earlier answer.
@Composable private fun Session.VisitProgress() {
    val (step, title) = when (page) {
        Page.FIND -> 1 to t("बच्चे की खोज", "Find child")
        Page.TALK -> 2 to t("बातचीत", "Conversation")
        Page.EXAM -> 3 to t("जाँच", "Exam")
        Page.REVIEW -> 4 to t("समीक्षा", "Review")
        Page.RESULT -> 5 to t("नतीजा", "Result")
        else -> return
    }
    Row(full, verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(t("चरण $step / 5", "Step $step of 5") + "  ·  " + title,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
            fontSize = 15.sp, lineHeight = 21.sp, fontWeight = FontWeight.SemiBold, color = Teal)
        Row(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            repeat(5) { i ->
                Box(Modifier.weight(1f).height(6.dp)
                    .background(if (i < step) Teal else Color(0xFFCFDDD8), CircleShape))
            }
        }
    }
}

@Composable fun Session.Shell() {
    LaunchedEffect(Unit) {
        while (true) {
            delay(1000)
            checkTimeout()
        }
    }
    if (locking) {
        BackHandler {}
        Column(Modifier.fillMaxSize().background(Paper).safeDrawingPadding().padding(24.dp)) {
            Heading(t("स्क्रीन लॉक है", "Screen locked"))
            LinearProgressIndicator(full)
        }
        return
    }
    var settings by remember(page) { mutableStateOf(false) }
    if (settings) VoiceSettings { settings = false }
    var leave by remember(page) { mutableStateOf(false) }
    var leavingResult by remember(page, id) { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    LaunchedEffect(page,index) { focus.clearFocus() }
    BackHandler(enabled=page != Page.LOGIN) {
        if (!busy) when(page) {
            Page.DOCTOR, Page.DISTRICT -> go(Page.BOARD)
            Page.EXAM -> if (editing || index == 0) go(Page.REVIEW) else index--
            Page.RESULT -> if (visit.str("status") == "ASSESSED") {
                leavingResult = true
            } else leaveResult()
            Page.REGISTER, Page.FOLLOW, Page.HISTORY -> { child=Obj(); go(Page.FIND) }
            Page.MOTHER, Page.SLIP -> go(Page.RESULT)
            else -> leave = true
        }
    }
    if (leavingResult) AlertDialog(
        onDismissRequest = { leavingResult = false },
        title = { Copy(t("नतीजे से बाहर जाएँ?", "Leave this result?")) },
        text = { Copy(t(
            "नतीजा सेव है। जाँच खुली रहेगी। इसे बच्चे के इतिहास से फिर खोल सकते हैं।",
            "The result is saved. The visit will stay open in the child’s history."
        )) },
        confirmButton = {
            TextButton(enabled = !busy, onClick = { leavingResult = false; leaveResult() }) {
                Copy(t("बच्चे की खोज पर जाएँ", "Return to search"), Teal)
            }
        },
        dismissButton = {
            TextButton(onClick = { leavingResult = false }) { Copy(t("यहीं रहें", "Stay")) }
        }
    )
    if (leave) AlertDialog(onDismissRequest={leave=false},title={Copy(t("बाहर निकलें?","Sign out?"))},
        confirmButton={ TextButton(onClick={ leave=false; signOut() }) { Copy(t("हाँ","Yes")) } },
        dismissButton={ TextButton(onClick={leave=false}) { Copy(t("रुकें","Stay")) } })
    Column(Modifier.fillMaxSize().background(Paper).safeDrawingPadding().imePadding()
        .padding(horizontal=20.dp)) {
        Row(full.heightIn(min=66.dp),verticalAlignment=Alignment.CenterVertically) {
            Image(painterResource(R.drawable.saans),contentDescription=null,
                modifier=Modifier.size(36.dp).background(Teal,RoundedCornerShape(9.dp)))
            Spacer(Modifier.width(9.dp))
            Text(t("साँस","Saans"),Modifier.weight(1f),color=Ink,fontSize=21.sp,fontWeight=FontWeight.Bold)
            val settingsLabel = t("आवाज़ की सेटिंग", "Voice settings")
            IconButton(enabled = !busy, onClick = {
                handsFree = false
                voice.stop()
                settings = true
            }, modifier = Modifier.semantics { contentDescription = settingsLabel }) {
                Text("⚙", fontSize = 26.sp, color = if (voice.options.gnaniStt || voice.options.pollyTts) Teal else Ink)
            }
            TextButton(enabled=!busy,onClick={ handsFree=false; voice.stop(); hi=!hi }) { Text(t("English","हिन्दी"),fontSize=16.sp) }
            if (page != Page.LOGIN) TextButton(enabled=!busy,onClick={backgroundCount++; leave=true}) { Text(t("बाहर","Exit")) }
        }
        if (BuildConfig.DEMO_CAPTURE) Text("DEMO · कृत्रिम डेटा / Synthetic records only",color=Rust)
        SyncStatus()
        if (busy) LinearProgressIndicator(full)
        if (error.isNotEmpty()) Text(error,full.background(Color(0xFFFFE7DC),round).padding(12.dp),color=Rust)
        if (stale) Action(t("फिर से लोड करें","Reload record")) { reload() }
        if (child.length()>0 && page!=Page.HISTORY) Copy(name(child)+"  ·  "+visit.str("ageMonths")+t(" महीने"," months"),Teal)
        key(page,index) {
            // Keep the microphone launcher alive when scrolling a new Didi reply into view.
            val replyId = if (page == Page.TALK) turn.obj("reply").str("eventId") else null
            val scroll = key(replyId) { rememberScrollState() }
            Column(full.verticalScroll(scroll).padding(vertical=12.dp),
                verticalArrangement=Arrangement.spacedBy(16.dp)) {
                VisitProgress()
                when(page) {
                    Page.LOGIN -> Login()
                    Page.RECOVERY -> DraftRecovery()
                    Page.FIND -> Find()
                    Page.TALK -> Talk()
                    Page.EXAM -> Exam()
                    Page.REVIEW -> Review()
                    Page.RESULT -> Result()
                    Page.BOARD -> Board()
                    Page.DOCTOR -> Doctor()
                    Page.DISTRICT -> District()
                    Page.REGISTER -> Register()
                    Page.HISTORY -> History()
                    Page.MOTHER -> Mother()
                    Page.SLIP -> Slip()
                    Page.FOLLOW -> FollowUps()
                }
                Spacer(Modifier.height(20.dp))
            }
        }
    }
}

internal fun String.indianDigits(max: Int) = mapNotNull { it.digitToIntOrNull() }.take(max).joinToString("")

@Composable private fun DemoHint(message: String) {
    Text(message, modifier=full, textAlign=TextAlign.Center, color=Color(0xFF606865),
        fontSize=14.sp, lineHeight=21.sp)
}

@Composable fun Session.Login() {
    var phone by remember { mutableStateOf("") }
    var pin by remember { mutableStateOf("") }
    Spacer(Modifier.height(24.dp))
    Heading(t("नमस्ते","Welcome"))
    Copy(t("बच्चे की साँस की जाँच के लिए प्रवेश करें।","Sign in to check a child’s breathing."))
    Panel {
        Input(t("मोबाइल नंबर","Mobile number"),phone,KeyboardType.Phone) { phone=it.indianDigits(10) }
        Input(t("चार अंकों का पिन","4-digit PIN"),pin,KeyboardType.NumberPassword) { pin=it.indianDigits(4) }
        Action(t("प्रवेश करें","Sign in"),phone.length==10 && pin.length==4) { login(phone,pin); pin="" }
    }
    DemoHint(t(
        "डेमो नर्स · 9811111111 · पिन 1460\nडेमो डॉक्टर · 9822222222 · पिन 4501",
        "Demo nurse · 9811111111 · PIN 1460\nDemo doctor · 9822222222 · PIN 4501"
    ))
}

@Composable fun Session.Find() {
    Heading(t("बच्चे को खोजें","Find child"))
    Action(t("नया परिवार","New family"), secondary = true) { register() }
    Input(t("परिवार का मोबाइल नंबर","Family phone number"),phone,KeyboardType.Phone) {
        phone=it.indianDigits(10); children=null; consentSaved=false
    }
    Action(t("खोजें","Search"),phone.length==10) { search(phone) }
    if (consentSaved) Copy(t("नई सहमति सेव हो गई।","Updated consent saved."),Teal)
    if (children?.isEmpty()==true) Copy(t("कोई रिकॉर्ड नहीं मिला।","No matching records."))
    children?.forEach { match ->
        val adult = match.obj("caregiver")
        Copy(name(adult)+" · "+adult.obj("place").str("village"),Teal)
        match.rows("children").forEach { c ->
            Panel {
                Heading(name(c))
                Copy(t("जन्म तिथि","Born")+"  "+c.str("dateOfBirth"))
                val summary = c.obj("historySummary")
                if (summary.optInt("visitCount")>0) Copy(t("पिछली जाँच","Last visit")+" · "+summary.str("lastVisitAt").take(10))
                Conditions(c)
                Action(t("जाँच शुरू करें","Start check")) { start(c,adult) }
                TextButton(enabled=!busy,onClick={register(adult,c,true)}) { Copy(t("सहमति बदलें","Update consent")) }
                TextButton(enabled=!busy,onClick={showHistory(c)}) { Copy(t("इतिहास और अधूरी जाँच","History and unfinished visits")) }
            }
        }
        Action(t("इसी परिवार में बच्चा जोड़ें","Add child to this family"),secondary=true) { register(adult) }
    }
    TextButton(enabled=!busy,onClick={followUps()}) { Copy(t("आज के फ़ॉलो-अप","Due follow-ups")) }
    if (children.isNullOrEmpty()) DemoHint(t(
        "डेमो परिवार · कविता को खोजें · 9833333333",
        "Demo family · Search for Kavita · 9833333333"
    ))
}

@Composable private fun Session.DraftRecovery() {
    var confirming by remember { mutableStateOf(false) }
    Heading(t("ड्राफ़्ट नहीं खुला", "Could not open the draft"))
    Copy(t("फ़ोन पर सेव अधूरी जाँच सुरक्षित रखी है। फिर कोशिश करें या बाहर जाएँ।",
        "The local draft has been kept. Retry or sign out to keep it for later."))
    Action(t("फिर कोशिश करें", "Retry")) { retryDraft() }
    Action(t("बाहर जाएँ", "Sign out"), secondary=true) { signOut() }
    TextButton(enabled=!busy, onClick={ confirming=true }) {
        Copy(t("ड्राफ़्ट हटाकर आगे बढ़ें", "Discard draft and continue"), Rust)
    }
    if (confirming) AlertDialog(
        onDismissRequest={ confirming=false },
        title={ Copy(t("फ़ोन से ड्राफ़्ट हटाएँ?", "Delete the local draft?")) },
        text={ Copy(t("बिना भेजे जवाब हमेशा के लिए मिट जाएँगे। नई जाँच शुरू करने से पहले इतिहास देखें।",
            "Unsynced answers will be permanently lost. Check visit history before starting another visit.")) },
        confirmButton={ TextButton(onClick={ confirming=false; discardUnreadable() }) {
            Copy(t("हटाएँ", "Discard"), Rust)
        } },
        dismissButton={ TextButton(onClick={ confirming=false }) { Copy(t("रखें", "Keep draft")) } }
    )
}

@Composable private fun Session.VoiceSettings(dismiss: () -> Unit) {
    val options = voice.options
    AlertDialog(
        onDismissRequest = { dismiss() },
        title = { Text(t("आवाज़ की सेटिंग", "Voice settings")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                VoiceSwitch(
                    t("आवाज़ पहचानें", "Speech recognition"), "Gnani", options.gnaniStt
                ) { voice.select(voice.options.copy(gnaniStt = it)) }
                VoiceSwitch(
                    t("पढ़कर सुनाएँ", "Read aloud"), "Amazon Polly", options.pollyTts
                ) { voice.select(voice.options.copy(pollyTts = it)) }
                Text(t("चालू करने पर Gnani को माइक की आवाज़ या Amazon Polly को पढ़ने का पाठ भेजा जाता है। इसके लिए इंटरनेट और परिवार की अनुमति ज़रूरी है।",
                    "When enabled, Gnani receives microphone audio and Amazon Polly receives text to read aloud. Use cloud services with permission and an internet connection."),
                    fontSize = 16.sp, lineHeight = 23.sp, color = Ink)
                Text(t("बंद होने पर फ़ोन की सेवा इस्तेमाल होती है। दोनों चुनाव इस फ़ोन पर सेव रहेंगे।",
                    "Off uses this phone’s built-in service. Both choices are saved on this phone."),
                    fontSize = 16.sp, lineHeight = 23.sp, color = Ink)
            }
        },
        confirmButton = { TextButton(onClick = { dismiss() }) { Text(t("ठीक है", "Done")) } }
    )
}

@Composable
private fun Session.VoiceSwitch(label: String, provider: String, enabled: Boolean, update: (Boolean) -> Unit) {
    Row(
        full.background(if (enabled) Mint else Paper, round)
            .toggleable(value = enabled, role = Role.Switch, onValueChange = update)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Column(Modifier.weight(1f)) {
            Text(label, fontWeight = FontWeight.Bold, fontSize = 17.sp, color = Ink)
            Text(provider, fontSize = 16.sp, color = Teal)
            Text(if (enabled) t("क्लाउड चालू", "Cloud on") else t("फ़ोन · डिफ़ॉल्ट", "On device · default"),
                fontSize = 14.sp, color = Ink)
        }
        Switch(checked = enabled, onCheckedChange = null)
    }
}
