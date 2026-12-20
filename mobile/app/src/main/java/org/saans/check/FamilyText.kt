package org.saans.check

internal data class FamilyText(val family: List<String>, val care: List<String>)

// Show and read only the selected, verified server text. Old visits may have no English copy.
internal fun familyText(hi: Boolean, lines: (String) -> List<String>): FamilyText? {
    val hindi = FamilyText(lines("familyHi"), lines("careHi"))
    val english = FamilyText(lines("familyEn"), lines("careEn"))
    if (hindi.family.size !in 4..6 || hindi.care.size !in 2..4) return null
    val historical = english.family.isEmpty() && english.care.isEmpty()
    if (!historical && (english.family.size != hindi.family.size || english.care.size != hindi.care.size)) return null
    if ((hindi.family + hindi.care + english.family + english.care).any { it.isBlank() }) return null
    return if (hi) hindi else english.takeUnless { historical }
}

// A fragment selects the language without changing the signed query sent to S3.
internal fun familyPageLink(raw: String, hi: Boolean): String {
    val signed = raw.substringBefore('#')
    return if (hi || signed.isBlank()) signed else "$signed#en"
}
