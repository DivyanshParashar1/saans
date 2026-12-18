"""Route handlers. Each takes a ``saans.api.app.Request`` and returns data (or ``(status, data)``)."""

from __future__ import annotations

import time
from typing import Any

from saans.api import findings as F
from saans.api.errors import bad_request, not_found
from saans.db.repo import NotFound
from saans.models.enums import (
    AgentName,
    EventType,
    FindingSource,
    FollowUpOutcome,
    MoDiagnosis,
    MoDisposition,
    SuggestionStatus,
    VisitStatus,
)
from saans.models.events import AgentRunEvent, EditEvent
from saans.models.people import Caregiver, Child, Consent
from saans.models.visit import Complaint, MissingFindings, MoReview, Referral


def _enum(cls, value, name: str):
    try:
        return cls(value)
    except (ValueError, TypeError):
        raise bad_request(f"{name} must be one of: {', '.join(m.value for m in cls)}") from None


def _own_visit(req) -> Any:
    return req.store.get_visit(req.params["visit_id"])


class _Names:
    """Per-request cache of name lookups; a missing record just gives no name."""

    def __init__(self, store) -> None:
        self._store = store
        self._cache: dict[tuple[str, str], Any] = {}

    def _get(self, kind: str, key: str | None, getter):
        if not key:
            return None
        if (kind, key) not in self._cache:
            try:
                self._cache[(kind, key)] = getter(key)
            except NotFound:
                self._cache[(kind, key)] = None
        return self._cache[(kind, key)]

    def child(self, child_id):
        return self._get("child", child_id, self._store.get_child)

    def worker(self, worker_id):
        return self._get("worker", worker_id, self._store.get_worker)

    def facility(self, facility_id):
        return self._get("facility", facility_id, self._store.get_facility)


def _display(visit, names: _Names) -> dict:
    """Read-only names for the screens (never stored): child, referring worker, facilities."""
    child = names.child(visit.child_id)
    worker = names.worker(visit.worker_id)
    from_fac = names.facility(visit.facility_id)
    to_fac = names.facility(visit.referral.to_facility_id) if visit.referral else None
    out = {
        "childName": child and child.name,
        "childNameHi": child and child.name_hi,
        "workerName": worker and worker.name,
        "workerNameHi": worker and worker.name_hi,
        "workerTitle": worker and worker.title.value,
        "fromFacilityName": from_fac and from_fac.name,
        "toFacilityName": to_fac and to_fac.name,
    }
    return {k: v for k, v in out.items() if v}


def _present(visit, names: _Names) -> dict:
    """The visit as JSON plus ``display`` and, when the output bucket is set, presigned links in ``outputs``."""
    from saans.outputs.speech import output_urls

    data = visit.model_dump(by_alias=True, mode="json", exclude_none=True)
    data["display"] = _display(visit, names)
    if visit.outputs is not None:
        data["outputs"].update(output_urls(visit.outputs))
    return data


# --- people and places ---


def me(req):
    out = {"worker": req.worker}
    try:
        out["facility"] = req.store.get_facility(req.worker.facility_id)
    except NotFound:
        pass
    return out


def get_facility(req):
    return req.store.get_facility(req.params["facility_id"])


def find_children(req):
    phone = req.query.get("phone")
    if not phone:
        raise bad_request("phone is required")
    return [{"caregiver": c, "children": kids} for c, kids in req.store.find_children(phone)]


def create_caregiver(req):
    body = dict(req.json_object())
    body.pop("caregiverId", None)
    body["registeredByWorkerId"] = req.worker.worker_id
    body["registeredAtFacilityId"] = req.worker.facility_id
    return 201, req.store.put_caregiver(Caregiver.model_validate(body))


def create_child(req):
    body = dict(req.json_object())
    body.pop("childId", None)
    child = Child.model_validate(body)
    req.store.get_caregiver(child.caregiver_id)  # 404 if the caregiver does not exist
    child.history_summary = Child.model_fields["history_summary"].default_factory()
    child.home_facility_id = child.home_facility_id or req.worker.facility_id
    return 201, req.store.put_child(child)


def get_caregiver(req):
    return req.store.get_caregiver(req.params["caregiver_id"])


def get_child(req):
    return req.store.get_child(req.params["child_id"])


def child_visits(req):
    try:
        limit = int(req.query.get("limit", 5))
    except ValueError:
        raise bad_request("limit must be a number") from None
    if limit < 1:
        raise bad_request("limit must be at least 1")
    req.store.get_child(req.params["child_id"])
    return req.store.child_visits(req.params["child_id"], limit=limit)


def create_consent(req):
    body = dict(req.json_object())
    body.pop("consentId", None)
    body.setdefault("witnessWorkerId", req.worker.worker_id)
    consent = Consent.model_validate(body)
    caregiver = req.store.get_caregiver(consent.caregiver_id)
    req.store.put_consent(consent)
    caregiver.active_consent_id = consent.consent_id
    req.store.put_caregiver(caregiver)
    return 201, consent


# --- visits ---


def start_visit(req):
    body = req.json_object()
    child_id = body.get("childId")
    if not child_id:
        raise bad_request("childId is required")
    child = req.store.get_child(child_id)
    consent_id = body.get("consentId")
    consent = None
    if consent_id:
        consent = req.store.get_consent(child.caregiver_id, consent_id)
    else:
        caregiver = req.store.get_caregiver(child.caregiver_id)
        if caregiver.active_consent_id:
            try:
                consent = req.store.get_consent(child.caregiver_id, caregiver.active_consent_id)
            except NotFound:
                consent = None
    if consent is not None and not consent.active:
        consent = None
    return 201, req.store.start_visit(child, req.worker, consent)


def get_visit(req):
    return _present(_own_visit(req), _Names(req.store))


def visit_events(req):
    visit = _own_visit(req)
    raw = req.query.get("type")
    kind = _enum(EventType, raw.upper(), "type") if raw else None
    return req.store.events(visit.visit_id, kind)


def _intake_visit(req):
    visit = _own_visit(req)
    if visit.status != VisitStatus.INTAKE:
        raise bad_request(f"visit is {visit.status.value}, intake is over")
    return visit


def intake(req):
    visit = _intake_visit(req)
    body = req.body if req.body is not None else {}
    if not isinstance(body, dict):
        raise bad_request("a JSON object body is required")
    text = body.get("text")
    if text is not None and (not isinstance(text, str) or not text.strip()):
        raise bad_request("text must be a non-empty string")
    return _intake_turn(req, visit, text)


def intake_audio(req):
    """The caregiver's spoken answer: transcribe it, then run the same intake turn as typed text."""
    import base64
    import binascii

    from saans.stt import AudioError, check_wav, get_transcriber

    visit = _intake_visit(req)
    body = req.json_object()
    raw = body.get("audioBase64")
    if not isinstance(raw, str) or not raw:
        raise bad_request("audioBase64 is required (16 kHz mono 16-bit WAV)")
    try:
        wav = base64.b64decode(raw, validate=True)
        check_wav(wav)
    except (binascii.Error, ValueError) as e:
        raise bad_request(str(e) if isinstance(e, AudioError) else "audioBase64 is not valid base64") from e
    transcriber = get_transcriber()
    try:
        heard = transcriber.transcribe(wav, "hi")
    except Exception:  # noqa: BLE001 - a speech failure must not break the visit: ask her to repeat
        return {"transcript": None, "heard": False, "error": "speech_unavailable"}
    if not heard.text:
        return {"transcript": "", "heard": False}
    out = _intake_turn(req, visit, heard.text, wav=wav, stt_confidence=heard.confidence)
    out["transcript"] = heard.text
    out["heard"] = True
    out["sttProvider"] = heard.provider
    out["sttLatencyMs"] = heard.latency_ms
    return out


class _NoChat:
    """Stands in when the chat model cannot even be configured: every call fails, so Didi uses the question bank."""

    provider = "none"
    model_id = "unavailable"

    def stream(self, *args, **kwargs):
        from saans.chat import ChatError

        raise ChatError("chat model is not configured")


def talk(req):
    """One turn of the talking agent: typed or spoken words in, Didi's reply (text and voice) out."""
    import base64
    import binascii

    from saans.agents.talk import DECIDED_BY, LANGUAGES, run_talk_turn
    from saans.chat.config import get_chat_client
    from saans.models.enums import Speaker
    from saans.models.events import TurnEvent
    from saans.outputs.speech import reply_audio
    from saans.stt import AudioError, check_wav, get_transcriber

    started = time.monotonic()
    visit = _intake_visit(req)
    body = req.body if req.body is not None else {}
    if not isinstance(body, dict):
        raise bad_request("a JSON object body is required")
    text = body.get("text")
    if text is not None and (not isinstance(text, str) or not text.strip()):
        raise bad_request("text must be a non-empty string")
    language = body.get("language")
    if language is not None and language not in LANGUAGES:
        raise bad_request("language must be en or hi")
    interrupted = body.get("interrupted")
    if interrupted is not None:
        played = interrupted.get("playedChars") if isinstance(interrupted, dict) else None
        if not (
            isinstance(interrupted, dict)
            and isinstance(interrupted.get("eventId"), str)
            and isinstance(played, int)
            and not isinstance(played, bool)
            and played >= 0
        ):
            raise bad_request("interrupted must be {eventId, playedChars}")
    raw = body.get("audioBase64")
    wav: bytes | None = None
    transcript: str | None = None
    stt_ms = 0
    stt_confidence: float | None = None
    if text is None and raw is not None:
        if not isinstance(raw, str) or not raw:
            raise bad_request("audioBase64 must be 16 kHz mono 16-bit WAV, base64")
        try:
            wav = base64.b64decode(raw, validate=True)
            check_wav(wav)
        except (binascii.Error, ValueError) as e:
            raise bad_request(
                str(e) if isinstance(e, AudioError) else "audioBase64 is not valid base64"
            ) from e
        try:
            heard = get_transcriber().transcribe(wav, language or visit.intake.language)
        except Exception:  # noqa: BLE001 - a speech failure must not break the visit: ask her to repeat
            return {"transcript": None, "heard": False, "error": "speech_unavailable"}
        if not heard.text or not heard.text.strip():
            return {"transcript": "", "heard": False}
        text, transcript = heard.text.strip(), heard.text.strip()
        stt_ms, stt_confidence = heard.latency_ms, heard.confidence

    child = req.store.get_child(visit.child_id)
    caregiver = req.store.get_caregiver(visit.caregiver_id)
    history = req.store.events(visit.visit_id)
    try:
        chat = get_chat_client()
    except Exception:  # noqa: BLE001
        chat = _NoChat()

    def apply_finding(fact, value):
        _write_finding(req, visit, fact, value, FindingSource.AGENT_SUGGESTED_CONFIRMED, DECIDED_BY)

    result = run_talk_turn(
        visit,
        child,
        caregiver,
        history,
        text,
        chat,
        apply_finding=apply_finding,
        language=language,
        interrupted=interrupted,
    )
    if text:
        if visit.complaint is None:
            visit.complaint = Complaint(transcript=text, language=visit.intake.language)
        else:
            visit.complaint.transcript = f"{visit.complaint.transcript}\n{text}"
    if result.done and visit.status == VisitStatus.INTAKE:
        req.store.set_status(visit, VisitStatus.EXAM, by=req.worker.worker_id)
    else:
        req.store.save_visit(visit)
    audio_key = _keep_audio(req, visit, wav) if wav else None
    for event in result.events:
        if wav and isinstance(event, TurnEvent) and event.speaker == Speaker.CAREGIVER:
            event.audio_key = audio_key
            event.stt_confidence = stt_confidence
        req.store.add_event(event)
    for event_id, status in result.decisions:
        req.store.decide_suggestion(visit.visit_id, event_id, status, DECIDED_BY)

    reply = result.reply
    reply_text = (reply.text_hi if result.language == "hi" else reply.text_en) if reply else None
    tts_started = time.monotonic()
    audio = reply_audio(reply_text, result.language) if reply_text else None
    tts_ms = int((time.monotonic() - tts_started) * 1000)
    return {
        "visit": _present(visit, _Names(req.store)),
        "language": result.language,
        "transcript": transcript,
        "heard": True,
        "reply": {"eventId": reply.event_id, "text": reply_text} if reply else None,
        "replyAudioBase64": base64.b64encode(audio).decode() if audio else None,
        "understood": result.understood,
        "missing": result.missing,
        "done": result.done,
        "timings": {
            "sttMs": stt_ms,
            "chatMs": result.chat_ms,
            "ttsMs": tts_ms,
            "totalMs": int((time.monotonic() - started) * 1000),
        },
        "error": result.error,
    }


def _keep_audio(req, visit, wav: bytes) -> str | None:
    """Store the recording only when the caregiver consented to audio recording."""
    import os

    bucket = os.environ.get("OUTPUT_BUCKET")
    if not bucket or not visit.consent_id:
        return None
    try:
        consent = req.store.get_consent(visit.caregiver_id, visit.consent_id)
    except NotFound:
        return None
    if not (consent.active and consent.scopes.audio_recording):
        return None
    import boto3

    from saans.ids import new_id

    key = f"visits/{visit.visit_id}/turns/{new_id()}.wav"
    boto3.client("s3").put_object(Bucket=bucket, Key=key, Body=wav, ContentType="audio/wav")
    return key


def _question_audio(text_hi: str | None) -> str | None:
    """Saans Didi's voice for the next question; None (the app then shows text only) if speech is off or fails."""
    if not text_hi:
        return None
    from saans.outputs.speech import from_env

    try:
        speech = from_env()
        return speech.question_url(text_hi) if speech else None
    except Exception:  # noqa: BLE001 - a voice failure must not break the visit
        return None


def _intake_turn(req, visit, text, *, wav: bytes | None = None, stt_confidence: float | None = None):
    from saans.agents.intake import run_intake_turn
    from saans.llm.factory import get_model_client
    from saans.models.enums import Speaker
    from saans.models.events import TurnEvent

    child = req.store.get_child(visit.child_id)
    caregiver = req.store.get_caregiver(visit.caregiver_id)
    history = req.store.events(visit.visit_id)
    result = run_intake_turn(visit, child, caregiver, history, text, get_model_client())

    if text:
        if visit.complaint is None:
            visit.complaint = Complaint(transcript=text)
        else:
            visit.complaint.transcript = f"{visit.complaint.transcript}\n{text}"
    # run_intake_turn owns visit.intake (asked facts, turns, missing facts, done); just persist it.
    if result.done and visit.status == VisitStatus.INTAKE:
        req.store.set_status(visit, VisitStatus.EXAM, by=req.worker.worker_id)
    else:
        req.store.save_visit(visit)
    audio_key = _keep_audio(req, visit, wav) if wav else None
    for event in result.events:
        if wav and isinstance(event, TurnEvent) and event.speaker == Speaker.CAREGIVER:
            event.audio_key = audio_key
            event.stt_confidence = stt_confidence
        req.store.add_event(event)
    suggestions = [e for e in result.events if e.type == EventType.SUGGESTION]
    return {
        "visit": visit,
        "questionHi": result.question_hi,
        "questionAudioUrl": _question_audio(result.question_hi),
        "targetFact": result.target_fact,
        "suggestions": suggestions,
        "done": bool(result.done),
    }


def _write_finding(req, visit, label, value, source, event_by) -> None:
    name, old, new = F.set_finding(visit.findings, label, value, source, event_by)
    if old != new:
        req.store.add_event(
            EditEvent(visit_id=visit.visit_id, field=name, from_value=old, to_value=new, by=event_by)
        )
    visit.intake.missing_facts = visit.findings.missing(visit.age_months)


def decide_suggestion(req):
    body = req.json_object()
    status = _enum(SuggestionStatus, body.get("decision"), "decision")
    if status == SuggestionStatus.SUGGESTED:
        raise bad_request("decision must be CONFIRMED or DISMISSED")
    visit = _own_visit(req)
    event_id = req.params["event_id"]
    suggestion = next(
        (e for e in req.store.events(visit.visit_id, EventType.SUGGESTION) if e.event_id == event_id), None
    )
    if suggestion is None:
        raise not_found(f"suggestion {event_id}")
    if status == SuggestionStatus.CONFIRMED:
        _write_finding(
            req,
            visit,
            suggestion.label,
            suggestion.value,
            FindingSource.AGENT_SUGGESTED_CONFIRMED,
            req.worker.worker_id,
        )
        req.store.save_visit(visit)
    req.store.decide_suggestion(visit.visit_id, event_id, status, req.worker.worker_id)
    return visit


def patch_findings(req):
    body = req.json_object()
    if "value" not in body:
        raise bad_request("value is required")
    source = _enum(FindingSource, body.get("source"), "source")
    visit = _own_visit(req)
    _write_finding(req, visit, body.get("field"), body["value"], source, req.worker.worker_id)
    return req.store.save_visit(visit)


def assess(req):
    import logging
    import os

    from saans.agents.assessment import default_deps, run_assessment
    from saans.llm.factory import get_model_client

    visit = _own_visit(req)
    if visit.status in (VisitStatus.CLOSED, VisitStatus.ABANDONED):
        raise bad_request(f"visit is {visit.status.value}")
    child = req.store.get_child(visit.child_id)
    started = time.monotonic()
    # The talking agent's chat model writes the slip; MedGemma (when its endpoint is set) gives an opinion.
    # With no usable chat model (not configured, or no key) MedGemma / the fake writes the slip as before.
    writer = None
    try:
        from saans.chat.adapter import ChatModelAdapter
        from saans.chat.config import get_chat_client

        chat = get_chat_client()
        if chat.provider != "fake":
            writer = ChatModelAdapter(chat)
    except Exception:
        logging.getLogger(__name__).warning(
            "chat client unavailable: MedGemma writes the slip", exc_info=True
        )
    medgemma = get_model_client() if os.environ.get("MEDGEMMA_ENDPOINT") else None
    try:
        events = req.store.events(visit.visit_id)
        result = run_assessment(
            visit,
            child,
            writer or medgemma or get_model_client(),
            clinical=medgemma if writer else None,
            events=events,
            **default_deps(),
        )
    except MissingFindings as e:
        # The review screen shows these for the worker to answer before assessing.
        raise bad_request(str(e), missing=e.missing) from e
    visit.rules = result.rules
    visit.assessment = result.assessment
    visit.outputs = result.outputs
    if visit.needs_referral():
        try:
            facility = req.store.get_facility(visit.facility_id)
            target = facility.referral_facility_id or facility.facility_id
        except NotFound:
            target = visit.facility_id
        visit.referral = Referral(to_facility_id=target)
    visit.follow_up = visit.plan_follow_up()
    req.store.set_status(visit, VisitStatus.ASSESSED, by=req.worker.worker_id)
    a = result.assessment
    req.store.add_event(
        AgentRunEvent(
            visit_id=visit.visit_id,
            agent=AgentName.ASSESSMENT,
            model_id=a.model_id,
            prompt_version=a.prompt_version,
            latency_ms=a.latency_ms if a.latency_ms is not None else int((time.monotonic() - started) * 1000),
        )
    )
    return _present(visit, _Names(req.store))


def set_status(req):
    status = _enum(VisitStatus, req.json_object().get("status"), "status")
    return req.store.set_status(_own_visit(req), status, by=req.worker.worker_id)


# --- MO board, review, follow-ups ---


def board(req):
    facility_id = req.query.get("facilityId") or req.worker.facility_id
    names = _Names(req.store)
    return [_present(v, names) for v in req.store.referral_board(facility_id, req.query_date())]


def received(req):
    return _present(req.store.mark_received(req.params["visit_id"], req.worker.worker_id), _Names(req.store))


def mo_review(req):
    body = req.json_object()
    review = MoReview(
        mo_worker_id=req.worker.worker_id,
        diagnosis=_enum(MoDiagnosis, body.get("diagnosis"), "diagnosis"),
        disposition=_enum(MoDisposition, body.get("disposition"), "disposition"),
        note=body.get("note"),
    )
    return _present(req.store.record_mo_review(req.params["visit_id"], review), _Names(req.store))


def follow_ups(req):
    facility_id = req.query.get("facilityId") or req.worker.facility_id
    names = _Names(req.store)
    return [_present(v, names) for v in req.store.follow_ups_due(facility_id, req.query_date())]


def record_follow_up(req):
    outcome = _enum(FollowUpOutcome, req.json_object().get("outcome"), "outcome")
    return req.store.record_follow_up(req.params["visit_id"], outcome, req.worker.worker_id)


TABLE = [
    ("GET", "/me", me, False),
    ("GET", "/facilities/{facility_id}", get_facility, False),
    ("GET", "/children", find_children, False),
    ("GET", "/caregivers/{caregiver_id}", get_caregiver, False),
    ("POST", "/caregivers", create_caregiver, False),
    ("POST", "/children", create_child, False),
    ("GET", "/children/{child_id}", get_child, False),
    ("GET", "/children/{child_id}/visits", child_visits, False),
    ("POST", "/consents", create_consent, False),
    ("POST", "/visits", start_visit, False),
    ("GET", "/visits/{visit_id}", get_visit, False),
    ("GET", "/visits/{visit_id}/events", visit_events, False),
    ("POST", "/visits/{visit_id}/intake", intake, False),
    ("POST", "/visits/{visit_id}/intake/audio", intake_audio, False),
    ("POST", "/visits/{visit_id}/talk", talk, False),
    ("POST", "/visits/{visit_id}/suggestions/{event_id}", decide_suggestion, False),
    ("PATCH", "/visits/{visit_id}/findings", patch_findings, False),
    ("POST", "/visits/{visit_id}/assess", assess, False),
    ("POST", "/visits/{visit_id}/status", set_status, False),
    ("GET", "/board", board, True),
    ("POST", "/visits/{visit_id}/received", received, True),
    ("POST", "/visits/{visit_id}/mo-review", mo_review, True),
    ("GET", "/follow-ups", follow_ups, False),
    ("POST", "/visits/{visit_id}/follow-up", record_follow_up, False),
]
