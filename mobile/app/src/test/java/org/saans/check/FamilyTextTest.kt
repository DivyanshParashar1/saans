package org.saans.check

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FamilyTextTest {
    private val english = FamilyText(List(4) { "English line $it" }, List(2) { "Care $it" })
    private val hindi = FamilyText(List(4) { "हिन्दी $it" }, List(2) { "देखभाल $it" })
    private val lines = mapOf("familyEn" to english.family, "careEn" to english.care,
        "familyHi" to hindi.family, "careHi" to hindi.care)

    @Test fun selectedLanguageOnly() {
        assertEquals(english, familyText(false, lines::getValue))
        assertEquals(hindi, familyText(true, lines::getValue))
    }

    @Test fun missingOrIncompleteEnglishNeverUsesHindi() {
        assertNull(familyText(false) { lines.minus("familyEn")[it].orEmpty() })
        assertNull(familyText(false) { if (it == "careEn") listOf("one", " ") else lines.getValue(it) })
        assertNull(familyText(false) { if (it == "familyEn") listOf("one") else lines.getValue(it) })
    }

    @Test fun historicalHindiIsValidButMismatchedTranslationsAreRejected() {
        val historical = lines.filterKeys { it.endsWith("Hi") }
        assertEquals(hindi, familyText(true) { historical[it].orEmpty() })
        assertNull(familyText(false) { historical[it].orEmpty() })
        for (hi in listOf(true, false)) {
            assertNull(familyText(hi) { if (it == "careEn") english.care + "extra" else lines.getValue(it) })
            assertNull(familyText(hi) { if (it == "familyEn") english.family + "extra" else lines.getValue(it) })
        }
    }

    @Test fun urlPreservesSignedQueryAndSelectsLanguage() {
        val url = "https://example.test/slip?signature=a%2Bb&expires=30"
        assertEquals("$url#en", familyPageLink(url, false))
        assertEquals(url, familyPageLink("$url#en", true))
        assertEquals("", familyPageLink("", false))
    }
}
