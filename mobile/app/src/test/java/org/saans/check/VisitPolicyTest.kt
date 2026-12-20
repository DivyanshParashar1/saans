package org.saans.check

import org.junit.Assert.*
import org.junit.Test

class VisitPolicyTest {
    @Test fun everyExamFieldHasBilingualIllustrations() {
        assertEquals(facts.keys, examGuides.keys)
        assertEquals(4, examGuides.getValue("spo2").size)
        assertTrue(examGuides.values.flatten().all { it.en.isNotBlank() && it.hi.isNotBlank() && it.image != 0 })
    }

    private val cough = "cough_days"
    private val fits = "danger_signs.convulsions"
    private val exam = listOf("breath_rate", "spo2", cough, fits)
    private val answers = mapOf(cough to IntakeAnswer("CONFIRMED","3"), fits to IntakeAnswer("CONFIRMED","false"))
    private val source = "AGENT_SUGGESTED_CONFIRMED"
    private fun stored(field: String) = SavedAnswer(source, answers[field]?.value.orEmpty())

    @Test fun confirmedFalseAndZeroCanBeReused() {
        val latest = answers + (cough to IntakeAnswer("CONFIRMED","0"))
        val questions = routineQuestions(exam, emptyList(), emptySet(), latest) {
            SavedAnswer(source, latest.getValue(it).value)
        }
        assertEquals(listOf("breath_rate", "spo2"), questions)
    }

    @Test fun mandatoryMeasurementsCannotBeSkipped() {
        val latest = exam.associateWith { IntakeAnswer("CONFIRMED", "3") }
        val questions = routineQuestions(exam, emptyList(), emptySet(), latest) { SavedAnswer(source, "3") }
        assertEquals(listOf("breath_rate", "spo2"), questions)
    }

    @Test fun unresolvedCorrectionOrDeniedFactKeepsQuestion() {
        for (status in listOf("PENDING","DENIED","")) {
            val latest = answers + (fits to IntakeAnswer(status,"false"))
            assertTrue(fits in routineQuestions(exam, emptyList(), emptySet(), latest, ::stored))
        }
    }

    @Test fun changesAndServerMissingOverrideConfirmedAnswers() {
        assertEquals(exam, routineQuestions(exam, listOf(cough), setOf(fits), answers, ::stored))
    }

    @Test fun mismatchBlankAndManualAnswersAreNeverAutoAccepted() {
        for (saved in listOf(SavedAnswer(source, ""), SavedAnswer(source, "5"), SavedAnswer("MANUAL", "3"))) {
            assertTrue(cough in routineQuestions(exam, emptyList(), emptySet(), answers) { saved })
        }
    }

    private fun manual(value: String) = SavedAnswer(if (value.isEmpty()) "" else "MANUAL", value)

    @Test fun retryPreservesSourceOnlyCorrectionAndFlagsIndependentSourceChanges() {
        val first = manual("42")
        val correction = SavedAnswer("COUNTED", "42")
        val other = SavedAnswer("DEVICE", "42.0")
        assertEquals(MergeDecision.KEEP_EDIT, mergeDecision(first, correction, first))
        assertEquals(MergeDecision.CONFLICT, mergeDecision(first, correction, other))
        assertEquals(MergeDecision.ACKNOWLEDGED, mergeDecision(first, correction, correction))
    }

    @Test fun retryAcknowledgesServerEquivalentNumericValues() {
        assertEquals(MergeDecision.ACKNOWLEDGED, mergeDecision(manual(""), manual("38.40"), manual("38.4")))
    }

    @Test fun retryDoesNotLoseConflictingOrUnsentAnswers() {
        assertEquals(MergeDecision.KEEP_EDIT, mergeDecision(manual(""), manual("false"), manual("")))
        assertEquals(MergeDecision.CONFLICT, mergeDecision(manual(""), manual("false"), manual("true")))
        assertEquals(MergeDecision.CONFLICT, mergeDecision(manual("5"), manual("6"), manual("")))
        assertEquals(MergeDecision.ACKNOWLEDGED, mergeDecision(manual(""), manual("false"), manual("false")))
    }

    @Test fun foregroundActivityExtendsOnlyAnActiveSession() {
        val clock = InactivityClock(0)
        clock.input(200_000)
        assertFalse(clock.expired(499_999))
        clock.input(500_000)
        assertTrue(clock.expired(500_000))
    }

    @Test fun backgroundExpirySurvivesResumeAndDeviceSleep() {
        val clock = InactivityClock(0)
        clock.pause(10_000)
        clock.pause(25_000)
        clock.resume(70_000)
        clock.input(70_001)
        assertTrue(clock.expired(70_001))
    }

    @Test fun briefAbsenceDoesNotResetForegroundTimeout() {
        val clock = InactivityClock(0)
        clock.pause(10_000)
        clock.resume(69_999)
        assertFalse(clock.expired(80_000))
        assertTrue(clock.expired(300_000))
    }
}
