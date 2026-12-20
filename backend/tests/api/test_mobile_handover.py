"""Keep the Android handover display contract aligned with the server template."""

from pathlib import Path

from saans.agents.clinical import MO_NOTE_DIFFERS
from saans.agents.slip_templates import mo_note

KOTLIN = Path(__file__).resolve().parents[3] / "mobile/app/src/main/java/org/saans/check"
DOCTOR = (KOTLIN / "Doctor.kt").read_text(encoding="utf-8")
FAMILY = (KOTLIN / "Family.kt").read_text(encoding="utf-8")


def test_handover_matches_only_complete_template_block():
    findings = dict(
        age_months=8,
        weight_kg=7.4,
        temp_c=38.4,
        spo2=93,
        breath_rate=56,
        cough_days=4,
        chest_indrawing=False,
        danger_signs=["convulsions"],
        red_flags=[],
        infant_signs=[],
    )
    reasons = ["Danger sign.", "Rapid breathing"]
    note = mo_note("REFER_NOW", findings, reasons, ["Earlier visit"], True, "Discuss", ["Recheck"])
    block = ". Rules fired: Danger sign.; Rapid breathing. History: "
    assert block in note
    assert "History: Earlier visit." in note and "Flags for the worker: Recheck." in note
    assert 'val block = ". Rules fired: " + english.joinToString("; ") + ". History: "' in DOCTOR
    assert 'note.replaceFirst(block, ". History: ")' in DOCTOR
    assert "rules.isNotEmpty() && reasons.size == rules.size && english.all" in DOCTOR


def test_board_and_printed_slip_share_reasons_and_warning():
    assert MO_NOTE_DIFFERS in DOCTOR
    assert "note.endsWith(DISAGREEMENT_SUFFIX)" in DOCTOR
    assert "The advisory opinion differs. The protocol result stands." in DOCTOR
    for screen in (DOCTOR, FAMILY):
        assert "val (reasons, note) = handover()" in screen
    assert "reasons.forEach { Copy(it) }" in DOCTOR
    assert 'reasons.joinToString("\\n")' in FAMILY
