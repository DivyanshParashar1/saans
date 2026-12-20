"""Source-level API drift checks. These complement the workflow replay and physical phone tests."""

import re
from pathlib import Path
from xml.etree import ElementTree

from saans.api.routes import TABLE
from saans.models.enums import FollowUpOutcome, MoDiagnosis, MoDisposition, RiskClass
from saans.models.visit import Findings

MAIN = Path(__file__).resolve().parents[3] / "mobile/app/src/main"
KOTLIN = MAIN / "java/org/saans/check"


def source(name):
    return (KOTLIN / (name + ".kt")).read_text(encoding="utf-8")


def route(method, path):
    return method, re.sub(r"\$\w+|\{\w+\}", "{}", path.partition("?")[0])


def test_mobile_routes_exist():
    calls = re.findall(r'request\("(GET|POST|PATCH)",\s*"(/[^"]+)"', source("Api"))
    paths = {route(method, path) for method, path in calls}
    server = {route(method, path) for method, path, _, _ in TABLE}
    assert paths <= server
    assert len(paths) >= 18
    assert ("POST", "/visits/{}/talk") in paths
    assert ("POST", "/visits/{}/assess") in paths
    assert ("POST", "/visits/{}/mo-review") in paths


def test_exam_labels_cover_protocol_and_doctor_choices():
    labels = source("Labels")
    for age in (0, 8, 59):
        for key in Findings().missing(age):
            assert f'"{key}" to (' in labels
    for enum, screen in (
        (RiskClass, "Labels"),
        (MoDiagnosis, "Doctor"),
        (MoDisposition, "Doctor"),
        (FollowUpOutcome, "FollowUps"),
    ):
        for item in enum:
            assert f'"{item.value}"' in source(screen)


def test_native_speech_and_transport_settings():
    attrs = ElementTree.parse(MAIN / "AndroidManifest.xml").find("application").attrib
    android = "{http://schemas.android.com/apk/res/android}"
    assert attrs[android + "allowBackup"] == attrs[android + "usesCleartextTraffic"] == "false"
    assert "createOnDeviceSpeechRecognizer" in source("Voice")
    assert 'getBoolean("gnani_polly", false)' in source("Voice")
    assert "if (!options.gnaniStt) return startMic" in source("Voice")
    assert "check(!hasRecording || gnaniStt)" in source("VoiceOptions")
    assert '"replyAudio" to route.replyAudio' in source("Session")
    assert "if (route.useVoiceEndpoint) api.cloudTalk(id,body) else api.talk(id,body)" in source("Session")
    assert 'remove("replyAudioBase64")' in source("Session")
    assert "GNANI_API_KEY" not in source("Api") + source("Voice")
    assert 'header("Authorization", "Bearer $token")' in source("Api")


def test_result_back_has_no_close_side_effect():
    shell, session, exam = source("MainActivity"), source("Session"), source("Exam")
    assert "complete()" not in shell and "leaveResult()" in shell
    leave = session.split("fun leaveResult()", 1)[1].split("fun complete()", 1)[0]
    assert "clearVisit()" in leave and "api.close(" not in leave
    assert session.count("api.close(") == 1
    assert exam.count("complete()") == 1
    assert re.search(r'"Finish visit".*?\{ complete\(\) \}', exam)


def test_network_and_draft_status_are_independent_of_scroll():
    manifest = ElementTree.parse(MAIN / "AndroidManifest.xml")
    permissions = {
        node.attrib["{http://schemas.android.com/apk/res/android}name"]
        for node in manifest.findall("uses-permission")
    }
    assert "android.permission.ACCESS_NETWORK_STATE" in permissions
    shell, status = source("MainActivity"), source("SyncStatus")
    assert shell.index("SyncStatus()") < shell.index("verticalScroll(")
    assert "NET_CAPABILITY_VALIDATED" in status and "unregisterNetworkCallback" in status
    assert "SnapshotState.FAILED" in status and "changes.size" in status
    assert "SnapshotState.SAVED" in status and "sync pending" in status


def test_nurse_steps_and_priority_controls():
    shell = source("MainActivity")
    for step, page in enumerate(("FIND", "TALK", "EXAM", "REVIEW", "RESULT"), 1):
        assert f"Page.{page} -> {step} to t(" in shell
    talk = source("Talk")
    assert "OutlinedTextField" in talk and "voice.listen" in talk
    assert talk.index("pending.forEach") < talk.index("beginExam()") < talk.index("if (open) resolved")
    result = source("Exam").split("fun Session.Result()", 1)[1]
    assert result.index("flags.forEach") < result.index("resultReason(rules)")
    assert result.index("if (disagrees)") < result.index("Show to mother") < result.index("Slip and QR code")


def test_terminal_reload_retains_the_encrypted_copy_until_reviewed():
    session = source("Session")
    assert session.count("showTerminalVisit(current)") == 2  # assess and reload
    terminal = session.split("suspend fun showTerminalVisit", 1)[1].split("fun resolveLocalCopy", 1)[0]
    assert '"ABANDONED"' in terminal and "persist()" in terminal
    assert "clearVisit()" not in terminal and "changes.clear()" not in terminal
    assert "if (page == Page.RESULT && !hasUnsentData) clearVisit()" in session
    assert "text = saved.unsent" in session and 'data.str("unsent")' in source("VisitDraftStore")
    assert 'if (message.isNotBlank()) text = ""' in session
    assert "lastOrNull()!=unsent" not in session
    assert 'copy.remove("reply")' in session
    assert "if (hasUnsentData) TerminalConflict()" in source("Exam")
    assert "resolveLocalCopy()" in source("Conflict")


def test_exam_rejects_interrupted_counts_and_invalid_readings():
    shell, exam = source("MainActivity"), source("Exam")
    assert "if (!hasFocus && ::session.isInitialized) session.backgroundCount++" in shell
    assert "backgroundCount++" in shell.split("override fun onPause()", 1)[1].split("super.onPause()", 1)[0]
    assert "backgroundCount++; leave=true" in shell
    assert "startedIn!=backgroundCount || !view.hasWindowFocus()" in exam
    assert 'field == "spo2" && number.toDouble() > 100' in exam
    assert 'field == "weight_kg" && number.toDouble() == 0.0' in exam
    assert "measurementProblem(field, saved.toDoubleOrNull())" in exam


def test_board_fetches_one_detail_and_drops_it_on_exit():
    session = source("Session")
    assert "openReferral(row)" in source("Doctor")
    assert "api.visit(requested)" in session and "detail.boardSummary()" in session
    assert "visit.boardSummary()" in session
    assert "page == Page.DOCTOR && p != Page.DOCTOR" in session
    assert "it.boardSummary()" in source("Api")
    projection = source("BoardSummary")
    for field in ("complaint", "outputs", "findings", "transcript", "moNote", "diagnosis"):
        assert field not in projection


def test_unresolved_referral_is_visible_on_all_handoffs():
    for name in ("Exam", "Family"):
        assert 'visit.str("referralRouting") == "UNRESOLVED"' in source(name)
        assert "routingWarning()" in source(name)
    assert "listOf(warning) + family + care" in source("Family")


def test_recovery_and_signout_preserve_unsent_input():
    session, activity = source("Session"), source("MainActivity")
    assert "typeReply(it)" in source("Talk")
    assert "if (saveBeforeExit()) logout()" in session and "leave=false; signOut()" in activity
    assert "go(Page.RECOVERY)" in session and "retryDraft()" in activity
    assert "confirming=true" in activity and "discardUnreadable()" in activity
    assert "writes.withLock" in source("VisitDraftStore")
    assert activity.index("if (locking)") < activity.index("SyncStatus()")
    assert "session.resume()" in activity and "session.pause()" in activity


def test_new_family_is_independent_of_search_and_has_editable_phone():
    home = source("MainActivity").split("fun Session.Find()", 1)[1].split("fun Session.DraftRecovery", 1)[0]
    assert home.index('"New family"') < home.index("children?.forEach")
    assert 'if (children!=null) Action' not in home
    registration = source("Registration")
    assert '"Family phone number"), phone, KeyboardType.Phone' in registration
    assert "phone = it.indianDigits(10)" in registration
    assert "phone.length == 10" in registration
