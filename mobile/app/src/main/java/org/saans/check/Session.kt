package org.saans.check

import android.app.Activity
import android.os.SystemClock
import androidx.compose.runtime.*
import kotlinx.coroutines.*

internal enum class SnapshotState { NONE, WRITING, SAVED, FAILED }

enum class Page { LOGIN, RECOVERY, FIND, TALK, EXAM, REVIEW, RESULT, BOARD, DOCTOR, REGISTER, HISTORY, MOTHER, SLIP, FOLLOW, DISTRICT }

class Session(val activity: Activity, val scope: CoroutineScope, val voice: Voice) {
    @Volatile private var api = Api()
    init {
        voice.polly = { words, hindi -> api.polly(words, hindi) }
        voice.sendRecording = { audio, heard ->
            if (voice.options.gnaniStt && !busy && !paused && !locking && page == Page.TALK &&
                !turn.optBoolean("done") && text.isBlank()) {
                runTask { exchange("", heard, recording = audio) }
            }
        }
    }
    private var draft: VisitDraftStore? = null
    private var pendingReply: Job? = null
    private var clock = InactivityClock(SystemClock.elapsedRealtime())
    private var paused = false
    var locking by mutableStateOf(false)
        private set

    fun onInput() {
        val now = SystemClock.elapsedRealtime()
        checkTimeout()
        if (!locking) clock.input(now)
    }
    fun pause() {
        paused = true
        clock.pause(SystemClock.elapsedRealtime())
        handsFree = false
        voice.stop()
        if (page == Page.TALK && !busy && !locking) scheduleReplySave(0)
    }
    fun resume() {
        paused = false
        clock.resume(SystemClock.elapsedRealtime())
        checkTimeout()
    }
    fun checkTimeout() {
        if (page == Page.LOGIN || locking || !clock.expired(SystemClock.elapsedRealtime())) return
        // Hide data immediately. Let an in-flight update finish before clearing its session.
        locking = true
        handsFree = false
        voice.stop()
        backgroundCount++
        scope.launch {
            try {
                while (busy) delay(50)
                if (page != Page.LOGIN) expire()
            } finally { locking = false }
        }
    }
    private suspend fun saveBeforeExit(): Boolean {
        pendingReply?.cancel()
        return draft == null || id.isBlank() ||
            persist(if (page in setOf(Page.MOTHER, Page.SLIP)) Page.RESULT else page)
    }
    private suspend fun expire() {
        val saved = saveBeforeExit()
        logout()
        error = if (saved) t("दोबारा प्रवेश करें","Sign in again")
            else t("आखिरी बदलाव सेव नहीं हुए। दोबारा प्रवेश करें।","Last changes could not be saved. Sign in again.")
    }
    fun signOut() = runTask { if (saveBeforeExit()) logout() }

    fun typeReply(input: String) {
        if (page != Page.TALK || busy || locking) return
        onInput()
        if (locking) return
        handsFree = false
        voice.stop()
        text = input
        scheduleReplySave(300)
    }
    private fun scheduleReplySave(wait: Long) {
        pendingReply?.cancel()
        pendingReply = scope.launch {
            delay(wait)
            while (busy) delay(50)
            if (page == Page.TALK && !locking) persist()
        }
    }
    // Retain the exact POST body per child across timeouts, authentication and process death.
    private var starts = Obj()
    var hi by mutableStateOf(true)
    var page by mutableStateOf(Page.LOGIN)
    var busy by mutableStateOf(false)
    internal var snapshotState by mutableStateOf(SnapshotState.NONE)
        private set
    internal var syncing by mutableStateOf(false)
        private set
    var error by mutableStateOf("")
    var worker by mutableStateOf(Obj())
    var phone by mutableStateOf("")
    var consentSaved by mutableStateOf(false)
    var registration by mutableStateOf(Registration())
    var history by mutableStateOf(listOf<Obj>())
    var due by mutableStateOf(listOf<Obj>())
    var district by mutableStateOf<Obj?>(null)
    var districtDays by mutableIntStateOf(7)
    var boardDate by mutableStateOf(indiaToday())
    var lastWords by mutableStateOf("")
    var backgroundCount by mutableIntStateOf(0)
    var children by mutableStateOf<List<Obj>?>(null)
    var board by mutableStateOf<List<Obj>?>(null)
    var child by mutableStateOf(Obj())
    var visit by mutableStateOf(Obj())
    var turn by mutableStateOf(Obj())
    var text by mutableStateOf("")
    var handsFree by mutableStateOf(false)
    var missing by mutableStateOf(listOf<String>())
    var index by mutableIntStateOf(0)
    var editing by mutableStateOf(false)
    var examFields by mutableStateOf(emptyList<String>())
        private set
    val changes = mutableStateMapOf<String, Obj>()
    private val version get() = visit.getInt("version")
    var stale by mutableStateOf(false)
    val id get() = visit.str("visitId")
    val fields get() = (listOf("breath_rate","spo2","temp_c","weight_kg","cough_days") +
        facts.keys.filter { !it.startsWith("infant_signs.") || it in visit.obj("intake").lines("missingFacts") ||
            recorded(it).has("value") } + missing).distinct()

    fun t(h: String, e: String) = if (hi) h else e
    fun label(field: String) = facts[field]?.let { t(it.first,it.second) } ?: field
    fun risk(v: Obj) = v.obj("rules").str("riskClass").let { key ->
        classes[key]?.let { t(it.first,it.second) } ?: key
    }
    fun name(o: Obj, key: String = "name") = if (hi) o.str(key+"Hi").ifBlank { o.str(key) } else o.str(key)
    internal fun recorded(field: String): Obj {
        val head = field.substringBefore('.').replace(Regex("_([a-z])")) { it.groupValues[1].uppercase() }
        val row = visit.obj("findings").obj(head)
        return if ('.' in field) row.obj(field.substringAfter('.')) else row
    }
    fun value(field: String) = (changes[field] ?: recorded(field)).str("value")
    fun pretty(v: String) = when(v) {
        "true" -> t("हाँ","Yes")
        "false" -> t("नहीं","No")
        "" -> "—"
        else -> v
    }
    fun go(p: Page) {
        error = ""
        stale = false
        if (page in setOf(Page.TALK, Page.RESULT, Page.MOTHER, Page.REGISTER)) {
            handsFree = false
            voice.stop()
            voice.interruption = null
        }
        if (page == Page.DOCTOR && p != Page.DOCTOR) visit = Obj()
        page = p
    }
    private fun logout() {
        pendingReply?.cancel()
        go(Page.LOGIN)
        api = Api()
        draft = null
        starts = Obj()
        worker = Obj()
        children = null
        board = null
        district = null
        districtDays = 7
        due = emptyList()
        history = emptyList()
        phone = ""
        boardDate = indiaToday()
        reset()
    }
    private fun reset() {
        snapshotState = SnapshotState.NONE
        child = Obj()
        visit = Obj()
        turn = Obj()
        text = ""
        lastWords = ""
        registration = Registration()
        consentSaved=false
        changes.clear()
        missing = emptyList()
        index = 0
        editing = false
        examFields = emptyList()
    }
    fun runTask(sync: Boolean = false, task: suspend () -> Unit) {
        if (busy || locking) return
        busy = true
        syncing = sync
        error = ""
        scope.launch {
            try { task() }
            catch (e: CancellationException) { throw e }
            catch (e: ApiError) {
                when {
                    e.status == 409 && (id.isNotBlank() || page in setOf(Page.BOARD, Page.FOLLOW)) -> {
                        stale = true
                        error = t("रिकॉर्ड बदल गया है। फिर से लोड करें।","This record changed. Reload before continuing.")
                    }
                    e.status == 401 -> expire()
                    e.status == 400 && e.missing.isNotEmpty() -> {
                        missing = e.missing
                        go(Page.REVIEW)
                        persist()
                    }
                    e.code == "WRONG_PIN" || e.code.endsWith("NotAuthorizedException") ->
                        error = t("नंबर या पिन गलत है","Wrong phone or PIN")
                    e.code == "CHAT_UNAVAILABLE" -> error = t(
                        "दीदी का मॉडल अभी उपलब्ध नहीं है। जवाब सहेजा नहीं गया। फिर से भेजें।",
                        "Didi's model is unavailable. Nothing was saved. Send again.") + "\n" + e.message.orEmpty()
                    e.code == "CHAT_REPLY_REJECTED" || e.code == "READBACK_REJECTED" -> error = t(
                        "दीदी का जवाब सुरक्षा जाँच में रुक गया। कुछ सहेजा नहीं गया। फिर से भेजें।",
                        "Didi's reply failed a safety check. Nothing was saved. Send again.") + "\n" + e.message.orEmpty()
                    else -> error = e.message.orEmpty()
                }
            } catch (_: java.io.IOException) {
                error = t("कनेक्शन जाँचें और फिर कोशिश करें।","Check your connection and try again.")
            } catch (_: Exception) {
                error = t("काम पूरा नहीं हुआ। फिर कोशिश करें।","Could not complete this step. Try again.")
            } finally { syncing = false; busy = false }
        }
    }

    fun login(phone: String, pin: String) = runTask {
        // A corrupt or inaccessible draft must never leave state for the next login.
        logout()
        worker = withContext(Dispatchers.IO) { api.login(phone,pin) }
        clock = InactivityClock(SystemClock.elapsedRealtime())
        if (paused) clock.pause(SystemClock.elapsedRealtime())
        if (worker.str("role") in setOf("MO","DOCTOR")) {
            go(Page.BOARD)
            board = withContext(Dispatchers.IO) { api.board(boardDate.toString()) }
        } else {
            draft = VisitDraftStore(Draft(activity,worker.getString("workerId")))
            restoreDraft()
        }
    }

    fun retryDraft() = runTask { if (page == Page.RECOVERY) restoreDraft() }

    fun discardUnreadable() = runTask {
        if (page != Page.RECOVERY) return@runTask
        if (writeSnapshot(null)) go(Page.FIND)
    }

    private suspend fun restoreDraft() {
        try {
            val saved = checkNotNull(draft).restore(hi)
            starts = saved.starts
            missing = saved.missing
            hi = saved.hindi
            child = saved.child
            visit = saved.visit
            changes.putAll(saved.changes)
            if (id.isNotBlank()) snapshotState = SnapshotState.SAVED
            text = saved.unsent
            turn = saved.turn
            lastWords = saved.lastWords
            go(saved.destination)
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            // Keep the original encrypted bytes. Only the authenticated owner may discard them.
            reset()
            starts = Obj()
            go(Page.RECOVERY)
        }
    }
    fun search(phone: String) = runTask {
        consentSaved=false
        children = null
        children = withContext(Dispatchers.IO) { api.children(phone) }
    }
    fun showHistory(c: Obj) = runTask {
        history = withContext(Dispatchers.IO) { api.history(c.getString("childId")) }
        child = c
        go(Page.HISTORY)
    }
    fun resumeVisit(v: Obj) = runTask {
        val current = withContext(Dispatchers.IO) { api.visit(v.getString("visitId")) }
        check(current.getString("childId")==child.getString("childId"))
        if (current.str("status")=="ABANDONED") {
            error = t("यह जाँच बंद हो चुकी है।","This visit is no longer active.")
            return@runTask
        }
        openRecord(child, current, autoplay = false)
    }
    private suspend fun openRecord(c: Obj, current: Obj, autoplay: Boolean) {
        reset()
        child = c
        visit = current
        when (visit.str("status")) {
            "INTAKE" -> {
                go(Page.TALK)
                if (persist()) exchange("", autoplay = autoplay)
            }
            "EXAM", "REVIEW" -> { go(Page.REVIEW); persist() }
            else -> { go(Page.RESULT); persist() }
        }
    }
    fun register(caregiver: Obj? = null, existing: Obj? = null, consentOnly: Boolean = false) {
        consentSaved=false
        registration = Registration(caregiver,existing,consentOnly)
        go(Page.REGISTER)
    }
    fun submitRegistration(parent: Obj, kid: Obj, agreement: Obj) = runTask {
        val record = registration
        val retry = RegistrationRetry(
            Draft(activity, "registration/" + worker.getString("workerId")), record.retrySlots
        )
        try {
            val c = withContext(Dispatchers.IO) {
                val adult = record.caregiver ?: retry.post("caregiver", parent, api::caregiver)
                    .also { record.caregiver = it }
                val parentId = adult.getString("caregiverId")
                val created = record.child ?: retry.post("child", kid.put("caregiverId",parentId), api::child)
                    .also { record.child = it }
                if (record.consent == null) {
                    agreement.put("caregiverId", parentId)
                        .put("childIds", org.json.JSONArray().put(created.getString("childId")))
                    record.consent = retry.post("consent", agreement, api::consent).getString("consentId")
                }
                created
            }
            if (record.consentOnly) {
                withContext(Dispatchers.IO) { retry.complete() }
                registration = Registration()
                consentSaved = true
                go(Page.FIND)
            } else {
                openVisit(c, record.consent)
                if (page != Page.REGISTER) withContext(Dispatchers.IO) { retry.complete() }
            }
        } catch (e: ApiError) {
            if (page != Page.REGISTER || record.child == null || !(e.status == 409 || e.needsConsent)) throw e
            // A changed decision requires a fresh consent screen, with all options reset.
            withContext(Dispatchers.IO) { retry.complete() }
            registration = Registration(record.caregiver, record.child, record.consentOnly)
            error = t("सहमति बदल गई है। परिवार से दोबारा पूछें।", "Consent changed. Ask the family again.")
        }
    }
    fun start(c: Obj, caregiver: Obj) = runTask {
        try { openVisit(c,null) }
        catch (e: ApiError) {
            if (!e.needsConsent) throw e
            register(caregiver,c)
        }
    }
    private suspend fun openVisit(c: Obj, consent: String?) {
        val key = c.getString("childId")
        val previous = starts.optJSONObject(key)
        val request = if (previous != null && (consent == null || previous.str("consentId") == consent)) {
            previous
        } else {
            json("childId" to key, "requestId" to java.util.UUID.randomUUID().toString()).apply {
                if (consent != null) put("consentId", consent)
            }
        }
        starts.put(key, request)
        if (!saveStarts()) return
        val created = try {
            withContext(Dispatchers.IO) { api.start(request) }
        } catch (e: ApiError) {
            if (e.needsConsent || e.status == 409) {
                starts.remove(key)
                if (!saveStarts()) return
                if (e.status == 409) {
                    error = t("रिकॉर्ड बदल गया है। पहले इतिहास देखें।",
                        "The record changed. Check visit history before starting another check.")
                    return
                }
            }
            throw e
        }
        check(created.getString("childId") == key)
        starts.remove(key)
        // An earlier attempt may already have progressed on another device.
        if (created.str("status") == "ABANDONED") {
            if (saveStarts()) error = t("यह जाँच बंद हो चुकी है।","This visit is no longer active.")
            return
        }
        openRecord(c, created, autoplay = true)
    }
    fun decide(fact: Obj, confirmed: Boolean) = runTask {
        handsFree = false
        voice.stop()
        visit = withContext(Dispatchers.IO) { api.decide(id,fact.getString("eventId"),confirmed,version) }
        val copy = Obj(turn.toString())
        copy.rows("understood").first { it.str("eventId")==fact.str("eventId") }
            .put("status",if (confirmed) "CONFIRMED" else "DENIED")
        // A manually decided chip invalidates the question. Never replay a stale yes/no prompt.
        copy.remove("reply")
        voice.interruption = null
        turn = copy
        persist()
    }
    fun retryConversation() = runTask {
        if (page == Page.TALK && !stale && text.isBlank() && !turn.optBoolean("done") && persist()) {
            exchange("")
        }
    }
    fun send(message: String, heardEventId: String? = null) {
        if (busy || page != Page.TALK || turn.optBoolean("done") || message.isBlank()) return
        voice.stop()
        text = message.trim()
        runTask { if (persist()) exchange(text, heardEventId) }
    }
    private suspend fun exchange(message: String, heardEventId: String? = null, autoplay: Boolean = true,
                                 recording: String? = null) {
        val route = voice.options.route(hasRecording = recording != null, autoplay = autoplay)
        val body = json("replyAudio" to route.replyAudio, "expectedVersion" to version,
            "language" to t("hi","en"))
        if (message.isNotBlank() || recording != null) {
            if (recording != null) body.put("audioBase64",recording) else body.put("text",message)
            val previous = turn.obj("reply").str("eventId")
            val cut = voice.interruption?.takeIf { it.str("eventId") == previous }
            if (cut != null) body.put("interrupted",cut)
            else if (previous.isNotBlank() && heardEventId == previous && activity.hasWindowFocus()) {
                body.put("heardEventId", previous)
            }
        }
        val response = withContext(Dispatchers.IO) {
            if (route.useVoiceEndpoint) api.cloudTalk(id,body) else api.talk(id,body)
        }
        if (!response.optBoolean("heard", true)) {
            handsFree = false
            voice.failed = true
            error = t("आवाज़ समझ नहीं आई। फिर बोलें या लिखें।", "Could not transcribe. Speak again or type.")
            return
        }
        val mp3 = response.str("replyAudioBase64")
        voice.interruption = null
        turn = response.apply { remove("replyAudioBase64") }
        visit = turn.getJSONObject("visit")
        // Fetching conversation state is not an acknowledgement. Two answers may be identical.
        if (message.isNotBlank()) text = ""
        lastWords = response.str("transcript").ifBlank { message }.ifBlank { visit.obj("complaint").str("transcript").lines().lastOrNull().orEmpty() }
        persist()
        val reply = turn.obj("reply")
        if (turn.optBoolean("done")) handsFree = false
        if (!locking && !paused && autoplay && reply.str("text").isNotBlank() && activity.hasWindowFocus()) {
            if (route.replyAudio && mp3.isBlank()) {
                handsFree = false
                voice.failPlayback()
                return
            }
            voice.speak(
                reply.str("text"), turn.str("language") != "en", reply.str("eventId"), mp3 = mp3,
                bargeIn = if (handsFree && page == Page.TALK) ::send else null
            ) {
                if (handsFree && page==Page.TALK && activity.hasWindowFocus()) voice.listen(hi,::send)
            }
        }
    }
    private suspend fun saveStarts() = writeSnapshot(if (starts.length() == 0) null else json("starts" to starts))

    private suspend fun persist(
        destination: Page = page,
        unsent: String = text,
        edits: Map<String, Obj> = changes.toMap()
    ): Boolean =
        writeSnapshot(json("starts" to starts, "child" to child, "visit" to visit,
            "unsent" to unsent, "changes" to Obj(edits),
            "page" to destination.name,"lastWords" to lastWords,"hi" to hi,
            "missing" to org.json.JSONArray(missing),
            "turn" to Obj(turn.toString()).apply { remove("visit") }))

    private suspend fun writeSnapshot(data: Obj?): Boolean = try {
        snapshotState = SnapshotState.WRITING
        checkNotNull(draft).write(data)
        snapshotState = if (data?.has("visit") == true) SnapshotState.SAVED else SnapshotState.NONE
        true
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        snapshotState = SnapshotState.FAILED
        error = t("फ़ोन पर सेव नहीं हुआ।","Could not save on the phone.")
        false
    }
    fun beginExam() = runTask {
        if (!persist(Page.EXAM)) return@runTask
        val latest = turn.rows("understood").associate {
            it.str("fact") to IntakeAnswer(it.str("status"), it.str("value"))
        }
        examFields = routineQuestions(fields, missing, changes.keys, latest) { field ->
            val saved = recorded(field)
            saved.asSavedAnswer()
        }
        index = 0
        editing = false
        go(Page.EXAM)
    }
    fun answer(field: String, v: Any, source: String) = runTask {
        changes[field] = json("value" to v,"source" to source)
        missing = missing - field
        if (!persist()) return@runTask
        error = ""
        if (editing || index == examFields.lastIndex) go(Page.REVIEW) else index++
    }
    fun edit(field: String) {
        examFields = listOf(field)
        index = 0
        editing = true
        go(Page.EXAM)
    }
    fun assess() = runTask(sync = true) {
        if (text.isNotBlank()) return@runTask
        // An assessment may already have succeeded before a connection dropped.
        val current = withContext(Dispatchers.IO) { api.visit(id) }
        if (showTerminalVisit(current)) return@runTask
        if (current.optInt("version") != visit.optInt("version")) {
            mergeServer(current)
            return@runTask
        }
        // Serialize updates to respect the server's visit version. Retry only unsynced edits.
        for ((field, entry) in changes.toMap()) {
            visit = withContext(Dispatchers.IO) { api.record(id,field,entry.get("value"),entry.getString("source"),version) }
            changes.remove(field)
            if (!persist()) return@runTask
        }
        visit = withContext(Dispatchers.IO) { api.assess(id,version) }
        go(Page.RESULT)
        persist()
    }
    private fun Obj.asSavedAnswer() = SavedAnswer(str("source"), str("value"))

    private suspend fun mergeServer(current: Obj) {
        val before = changes.keys.associateWith { recorded(it).asSavedAnswer() }
        visit = current
        val conflicts = mutableListOf<String>()
        for ((field,old) in before) {
            val server = recorded(field).asSavedAnswer()
            when (mergeDecision(old, changes.getValue(field).asSavedAnswer(), server)) {
                MergeDecision.ACKNOWLEDGED -> changes.remove(field)
                MergeDecision.CONFLICT -> conflicts.add(field)
                MergeDecision.KEEP_EDIT -> Unit
            }
        }
        missing = (missing + conflicts).distinct()
        go(Page.REVIEW)
        if (persist()) error = t("सर्वर पर बदलाव हुआ। जवाब फिर जाँचें।",
            "Server record changed. Check your answers before syncing.")
    }
    fun serverAnswer(field: String) = recorded(field).str("value")
    fun reload() = runTask {
        if (page==Page.TALK) {
            handsFree = false
            voice.stop()
        }
        when (page) {
            Page.DOCTOR, Page.BOARD -> {
                board = withContext(Dispatchers.IO) { api.board(boardDate.toString()) }
                go(Page.BOARD)
            }
            Page.FOLLOW -> {
                due = withContext(Dispatchers.IO) { api.due() }
                go(Page.FOLLOW)
            }
            else -> {
                val current = withContext(Dispatchers.IO) { api.visit(id) }
                check(current.getString("childId")==child.getString("childId"))
                when {
                    showTerminalVisit(current) -> return@runTask
                    page==Page.TALK && current.str("status")=="INTAKE" -> {
                        visit = current
                        stale=false
                        exchange("", autoplay = false)
                    }
                    else -> mergeServer(current)
                }
            }
        }
    }
    fun discardDraft() = runTask { clearVisit() }
    private suspend fun clearVisit() {
        if (saveStarts()) nextChild()
    }
    private fun nextChild() { reset(); children = null; phone = ""; history = emptyList(); go(Page.FIND) }
    // A terminal visit can belong to another device's assessment. Its status alone
    // cannot acknowledge this device's pending changes, even after a sign-in.
    val hasUnsentData get() = changes.isNotEmpty() || text.isNotBlank()

    private suspend fun showTerminalVisit(current: Obj): Boolean {
        val status = current.str("status")
        if (status !in setOf("ASSESSED", "CLOSED", "ABANDONED")) return false
        check(current.getString("visitId") == id && current.getString("childId") == child.getString("childId"))
        visit = current
        go(Page.RESULT)
        if (persist() && !hasUnsentData && status != "ABANDONED") {
            error = t("सर्वर पर पहले से दर्ज नतीजा दिखाया गया है।","Showing the result already saved on the server.")
        }
        return true
    }

    fun resolveLocalCopy() = runTask {
        if (page != Page.RESULT || !hasUnsentData) return@runTask
        // Clear the phone copy only after a separate explicit discard confirmation.
        if (visit.str("status") == "ABANDONED") clearVisit()
        else if (persist(unsent = "", edits = emptyMap())) {
            changes.clear()
            text = ""
        }
    }

    fun retryConflictSave() = runTask { persist() }
    fun discardReply() = runTask {
        if (page == Page.REVIEW && persist(unsent = "")) text = ""
    }

    fun leaveResult() = runTask {
        if (page == Page.RESULT && !hasUnsentData) clearVisit()
    }
    fun complete() = runTask {
        if (page != Page.RESULT || hasUnsentData) return@runTask
        if (visit.str("status")=="ASSESSED") visit = withContext(Dispatchers.IO) { api.close(id,version) }
        clearVisit()
    }
    fun renewLink() = runTask { visit = withContext(Dispatchers.IO) { api.visit(id) } }
    /** Ask the model to write a failed slip (or the family audio and page) again. The class never changes. */
    fun retrySlip() = runTask {
        visit = withContext(Dispatchers.IO) { api.slip(id, version) }
        persist()
    }
    fun followUps() = runTask {
        due = withContext(Dispatchers.IO) { api.due() }
        go(Page.FOLLOW)
    }
    fun follow(v: Obj, code: String) = runTask {
        withContext(Dispatchers.IO) { api.outcome(v.getString("visitId"),code,v.getInt("version")) }
        due = due.filterNot { it.str("visitId")==v.str("visitId") }
    }
    fun loadDistrict(days: Int) = runTask {
        districtDays = days
        district = null
        go(Page.DISTRICT)
        try {
            district = withContext(Dispatchers.IO) { api.district(days) }
        } catch (e: ApiError) {
            if (e.status !in listOf(404,503)) throw e
            error = t("ज़िले के आँकड़े अभी उपलब्ध नहीं हैं। बाद में फिर कोशिश करें।",
                "District data is unavailable. Please try again later.")
        }
    }
    fun refresh() = runTask { board = withContext(Dispatchers.IO) { api.board(boardDate.toString()) } }
    fun openReferral(row: Obj) = runTask {
        val requested = row.getString("visitId")
        val detail = withContext(Dispatchers.IO) { api.visit(requested) }
        check(detail.getString("visitId") == requested && detail.obj("referral").length() > 0)
        visit = detail
        board = board?.map { if (it.str("visitId") == requested) detail.boardSummary() else it }
        go(Page.DOCTOR)
    }
    fun updateDoctor(entry: Obj?) = runTask {
        visit = withContext(Dispatchers.IO) { if (entry == null) api.received(id,version) else api.review(id,entry,version) }
        board = board?.map { if (it.str("visitId") == id) visit.boardSummary() else it }
        if (entry != null) go(Page.BOARD)
    }
}
