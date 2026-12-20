"""Source checks for the nurse result and the data retained for review."""

from pathlib import Path

from saans.api.findings import set_finding
from saans.models.enums import FindingSource
from saans.models.visit import Findings

KOTLIN = Path(__file__).resolve().parents[3] / "mobile/app/src/main/java/org/saans/check"
EXAM = (KOTLIN / "Exam.kt").read_text(encoding="utf-8")
RESULT = EXAM.split("fun Session.Result()", 1)[1]


def test_result_separates_protocol_and_advisory_and_prioritizes_disagreement():
    assert '"clinicalOpinion"' in RESULT and '"consistentWithRules"' in RESULT
    assert RESULT.index("if (disagrees)") < RESULT.index("resultReason(rules)")
    assert RESULT.index("resultReason(rules)") < RESULT.index("ClinicalStatus(assessment)")
    clinical = EXAM.split("fun Session.ClinicalStatus(", 1)[1]
    assert 'when (assessment.str("clinicalStatus"))' in clinical
    assert clinical.index('"ok" ->') < clinical.index('"probableCondition"') < clinical.index('"failed" ->')
    assert '"reasoning"' in clinical and '"precautions"' not in clinical
    assert "FindingSources" not in EXAM and '"source"' not in RESULT


def test_protocol_reasons_never_use_model_or_template_text():
    assert RESULT.count("resultReason(rules)") == 1
    assert RESULT.index("resultReason(rules)") < RESULT.index("Show to mother")
    reason = EXAM.split("fun Session.resultReason(", 1)[1].split("/**", 1)[0]
    assert '"reasonHi"' in reason and '"reasonEn"' in reason
    assert ".distinct()" in reason and '"nurseExplanation"' not in reason
    assert 'when (assessment.str("slipStatus").ifBlank' not in EXAM
    assert RESULT.count("enabled = slipOk") == 2
    family = (KOTLIN / "Family.kt").read_text()
    assert 'opt("fallbackUsed") == false' in family and 'str("slipStatus") == "ok"' in family
    assert 'obj("guardrail").str("action") == "NONE"' in family
    assert family.count("return UnavailableSlip()") == 2
    assert "assessment.hasVerifiedSlip()" in (KOTLIN / "Doctor.kt").read_text()
    talk = (KOTLIN / "Talk.kt").read_text()
    assert "prompt.ifBlank" not in talk and "Tell me what happened." not in talk
    assert "retryConversation()" in talk


def test_correction_replaces_the_intake_label_but_preserves_the_new_source():
    review = EXAM.split("fun Session.Review()", 1)[1].split("\n}", 1)[0]
    assert "edit(f)" in review and "changes[f] ?: recorded(f)" in review
    assert '"AGENT_SUGGESTED_CONFIRMED"' in review
    findings = Findings()
    set_finding(findings, "cough_days", 4, FindingSource.AGENT_SUGGESTED_CONFIRMED, "worker")
    set_finding(findings, "cough_days", 5, FindingSource.CAREGIVER_ANSWER, "worker")
    corrected = findings.model_dump(mode="json", by_alias=True)["coughDays"]
    assert corrected["value"] == 5 and corrected["source"] == "CAREGIVER_ANSWER"
