package org.saans.check

// UI and synchronization decisions only. Assessment belongs to the API.
internal data class IntakeAnswer(val status: String, val value: String)
internal data class SavedAnswer(val source: String, val value: String)

internal fun routineQuestions(
    fields: List<String>,
    missing: Collection<String>,
    changes: Set<String>,
    latest: Map<String, IntakeAnswer>,
    recorded: (String) -> SavedAnswer
): List<String> = fields.filterNot { field ->
    // A pending correction can coexist with an older confirmed finding.
    if (field !in caregiverFields || field in missing || field in changes) return@filterNot false
    val chip = latest[field] ?: return@filterNot false
    val saved = recorded(field)
    chip.status == "CONFIRMED" && saved.source == "AGENT_SUGGESTED_CONFIRMED" &&
        saved.value.isNotBlank() && saved.value == chip.value
}

internal enum class MergeDecision { ACKNOWLEDGED, KEEP_EDIT, CONFLICT }

private fun sameValue(a: String, b: String): Boolean {
    if (a == b) return true
    val left = a.toBigDecimalOrNull() ?: return false
    val right = b.toBigDecimalOrNull() ?: return false
    return left.compareTo(right) == 0
}

private fun SavedAnswer.matches(other: SavedAnswer) =
    source == other.source && sameValue(value, other.value)

internal fun mergeDecision(original: SavedAnswer, local: SavedAnswer, server: SavedAnswer) = when {
    server.matches(local) -> MergeDecision.ACKNOWLEDGED
    server.matches(original) -> MergeDecision.KEEP_EDIT
    else -> MergeDecision.CONFLICT
}

// Use elapsed realtime (including deep sleep). An expired session cannot be revived by a tap.
internal class InactivityClock(now: Long) {
    private var lastInput = now
    private var awaySince: Long? = null

    fun expired(now: Long) = now - lastInput >= 300_000L ||
        awaySince?.let { now - it >= 60_000L } == true

    fun input(now: Long) {
        if (awaySince == null && !expired(now)) lastInput = now
    }

    fun pause(now: Long) {
        if (awaySince == null) awaySince = now
    }

    fun resume(now: Long) {
        if (!expired(now)) awaySince = null
    }
}
