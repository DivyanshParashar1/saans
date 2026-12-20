package org.saans.check

// Limit what stays in memory on the board, including responses from older servers.
private fun Obj.only(vararg keys: String) = Obj().also { summary ->
    for (key in keys) if (!isNull(key)) summary.put(key, get(key))
}

internal fun Obj.boardSummary(): Obj = only("visitId", "version", "ageMonths")
    .put("display", obj("display").only("childName", "childNameHi", "fromFacilityName"))
    .put("rules", obj("rules").only("riskClass"))
    .put("referral", obj("referral").only("status", "referredAt", "receivedAt"))
    .put("moReview", obj("moReview").only("reviewedAt"))
