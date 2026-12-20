package org.saans.check

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

// Decode fully before exposing anything to Compose. A failed read must never cause a write.
internal class RestoredDraft private constructor(
    val starts: Obj,
    val child: Obj,
    val visit: Obj,
    val changes: Map<String, Obj>,
    val missing: List<String>,
    val unsent: String,
    val turn: Obj,
    val lastWords: String,
    val hindi: Boolean,
    val destination: Page
) {
    companion object {
        fun decode(data: Obj?, defaultHindi: Boolean): RestoredDraft {
            val starts = data?.getJSONObject("starts") ?: Obj()
            for (key in starts.keys()) {
                val request = starts.getJSONObject(key)
                check(request.getString("childId") == key && request.getString("requestId").isNotBlank())
            }
            if (data == null || !data.has("visit")) {
                check(data == null || data.length() == 1)
                return RestoredDraft(starts, Obj(), Obj(), emptyMap(), emptyList(),
                    "", Obj(), "", defaultHindi, Page.FIND)
            }
            val child = data.getJSONObject("child")
            val visit = data.getJSONObject("visit")
            check(visit.getString("childId") == child.getString("childId"))
            check(visit.getString("visitId").isNotBlank())
            visit.getInt("version")
            val entries = data.getJSONObject("changes")
            val changes = entries.keys().asSequence().associateWith { field ->
                entries.getJSONObject(field).also {
                    check(!it.isNull("value") && it.getString("source").isNotBlank())
                }
            }
            val destination = when (data.str("page")) {
                "TALK" -> Page.TALK
                "RESULT" -> Page.RESULT
                else -> Page.REVIEW // Continue an interrupted exam at its remaining questions.
            }
            val turn = data.obj("turn")
            if (destination == Page.TALK) turn.rows("understood")
            return RestoredDraft(starts, child, visit, changes, data.lines("missing"),
                data.str("unsent"), turn, data.str("lastWords"), data.optBoolean("hi", defaultHindi), destination)
        }
    }
}

internal class VisitDraftStore(private val storage: Draft) {
    private val writes = Mutex()

    suspend fun restore(hindi: Boolean) = writes.withLock {
        withContext(Dispatchers.IO) { RestoredDraft.decode(storage.read(), hindi) }
    }

    suspend fun write(data: Obj?) {
        // Detach state before suspension. Serialize debounced input, submission and sign-out writes.
        val snapshot = data?.let { Obj(it.toString()) }
        writes.withLock {
            withContext(Dispatchers.IO) {
                if (snapshot == null) storage.clear() else storage.save(snapshot)
            }
        }
    }
}
