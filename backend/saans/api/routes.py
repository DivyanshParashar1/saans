"""Route handlers. Each takes a ``saans.api.app.Request`` and returns data (or ``(status, data)``)."""

from __future__ import annotations

import logging
import time
from typing import Any
from uuid import UUID

from saans.api import findings as F
from saans.api.district import district_summary
from saans.api.errors import ApiError, bad_request, forbidden, not_found
from saans.db.registration import save_registration
from saans.db.repo import Conflict, NotFound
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


def _check_version(req, visit, *, unchanged=False):
    # Clients with local drafts can detect stale edits before invoking an agent.
    # save_visit additionally checks the same version at write time.
    if isinstance(req.body, dict) and "expectedVersion" in req.body:
        expected = req.body["expectedVersion"]
        if type(expected) is not int or expected < 1:
            raise bad_request("expectedVersion must be a positive integer")
        if expected != visit.version and not (unchanged and expected + 1 == visit.version):
            raise Conflict("visit has changed, reload it before submitting")


def _local_visit(req) -> Any:
    visit = req.store.get_visit(req.params["visit_id"])
    if visit.facility_id != req.worker.facility_id:
        raise forbidden("visit belongs to another facility")
    return visit


def _own_visit(req) -> Any:
    visit = _local_visit(req)
    _check_version(req, visit)
    return visit


def _ensure_editable(visit):
    if visit.status in (VisitStatus.ASSESSED, VisitStatus.CLOSED, VisitStatus.ABANDONED):
        raise bad_request("cannot change a completed assessment")


def _editable_visit(req):
    visit = _own_visit(req)
    _ensure_editable(visit)
    return visit


def _referral(req):
    visit = req.store.get_visit(req.params["visit_id"])
    if not visit.referral:
        raise bad_request("visit has no referral")
    if visit.referral.to_facility_id != req.worker.facility_id:
        raise forbidden("referral belongs to another facility")
    _check_version(req, visit)
    return visit


def _local_facility(req):
    facility = req.worker.facility_id
    if req.query.get("facilityId") not in (None, "", facility):
        raise forbidden("cannot list another facility")
    return facility


def _local_child(req, child_id):
    child = req.store.get_child(child_id)
    if child.home_facility_id != req.worker.facility_id:
        raise forbidden("child belongs to another facility")
    return child


def _caregiver(req, caregiver_id, *, read=False):
    caregiver = req.store.get_caregiver(caregiver_id)
    if caregiver.registered_at_facility_id != req.worker.facility_id:
        if not read or req.worker.role.value not in ("MO", "DOCTOR"):
            raise forbidden("family belongs to another facility")
        origin = req.store.get_facility(caregiver.registered_at_facility_id)
        if origin.referral_facility_id != req.worker.facility_id:
            raise forbidden("family is outside the referral network")
    return caregiver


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

    visit = visit.for_display()
    data = visit.model_dump(by_alias=True, mode="json", exclude_none=True)
    data["display"] = _display(visit, names)
    if visit.outputs is not None:
        try:
            data["outputs"].update(output_urls(visit.outputs))
        except Exception:
            logging.getLogger(__name__).warning("Family links unavailable")
    return data


def _referral_detail(visit, names: _Names) -> dict:
    """A receiving doctor can read the handover without family links or the intake recording."""
    data = visit.for_display().model_dump(
        by_alias=True,
        mode="json",
        exclude_none=True,
        exclude={"complaint", "outputs", "consent_id", "training_use"},
    )
    data["display"] = _display(visit, names)
    return data


def _board_row(visit, names: _Names) -> dict:
    """Explicit list projection. Never generate signed links or include free-text notes."""
    row = visit.model_dump(
        mode="json",
        by_alias=True,
        exclude_none=True,
        include={
            "visit_id": True,
            "age_months": True,
            "version": True,
            "rules": {"risk_class"},
            "referral": {"status", "referred_at", "received_at"},
            "mo_review": {"reviewed_at"},
        },
    )
    row["display"] = _list_display(visit, names)
    return row


def _list_display(visit, names: _Names) -> dict:
    child = names.child(visit.child_id)
    origin = names.facility(visit.facility_id)
    display = {
        "childName": child and child.name,
        "childNameHi": child and child.name_hi,
        "fromFacilityName": origin and origin.name,
    }
    return {k: v for k, v in display.items() if v}


def _follow_up_row(visit, names: _Names) -> dict:
    """Only the identity, date and classification needed to confirm a follow-up."""
    row = visit.model_dump(
        mode="json",
        by_alias=True,
        exclude_none=True,
        include={
            "visit_id": True,
            "age_months": True,
            "visit_date": True,
            "version": True,
            "rules": {"risk_class"},
            "follow_up": {"due_date"},
        },
    )
    row["display"] = _list_display(visit, names)
    return row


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
    matches = []
    for caregiver in req.store.caregivers_by_phone(phone):
        if caregiver.registered_at_facility_id != req.worker.facility_id:
            continue
        kids = [
            child
            for child in req.store.children_of(caregiver.caregiver_id)
            if child.home_facility_id == req.worker.facility_id
        ]
        # The web client forwards a household-level activeConsentId. Omit that
        # hint for siblings so start_visit resolves the selected child's grant.
        if len(kids) > 1:
            caregiver.active_consent_id = None
        matches.append({"caregiver": caregiver, "children": kids})
    return matches


def create_caregiver(req):
    body = dict(req.json_object())
    for key in ("caregiverId", "caregiver_id", "activeConsentId", "active_consent_id"):
        body.pop(key, None)
    body["registeredByWorkerId"] = req.worker.worker_id
    body["registeredAtFacilityId"] = req.worker.facility_id
    return 201, save_registration(req.store, req.worker, body, Caregiver.model_validate(body))


def create_child(req):
    body = dict(req.json_object())
    body.pop("childId", None)
    body.pop("child_id", None)
    child = Child.model_validate(body)
    _caregiver(req, child.caregiver_id)
    child.history_summary = Child.model_fields["history_summary"].default_factory()
    child.home_facility_id = req.worker.facility_id
    return 201, save_registration(req.store, req.worker, body, child)


def get_caregiver(req):
    return _caregiver(req, req.params["caregiver_id"], read=True)


def get_child(req):
    return _local_child(req, req.params["child_id"])


def child_visits(req):
    try:
        limit = int(req.query.get("limit", 5))
    except ValueError:
        raise bad_request("limit must be a number") from None
    if limit < 1:
        raise bad_request("limit must be at least 1")
    child = _local_child(req, req.params["child_id"])
    return [
        v
        for v in req.store.child_visits(child.child_id, limit=limit)
        if v.facility_id == req.worker.facility_id
    ]


def create_consent(req):
    body = dict(req.json_object())
    # The server owns identity and chronology. A client cannot backdate,
    # future-date or replace an earlier decision.
    for key in ("consentId", "consent_id", "givenAt", "given_at", "withdrawnAt", "withdrawn_at"):
        body.pop(key, None)
    body["witnessWorkerId"] = req.worker.worker_id
    consent = Consent.model_validate(body)
    caregiver = _caregiver(req, consent.caregiver_id)
    if not consent.child_ids or any(
        _local_child(req, cid).caregiver_id != caregiver.caregiver_id for cid in consent.child_ids
    ):
        raise bad_request("consent must cover this caregiver's children")
    return 201, save_registration(req.store, req.worker, body, consent)


# --- visits ---


def start_visit(req):
    body = req.json_object()
    child_id = body.get("childId")
    if not child_id:
        raise bad_request("childId is required")
    child = _local_child(req, child_id)
    consent_id = body.get("consentId")
    consent = req.store.latest_child_consent(child.caregiver_id, child_id)
    if (
        consent is None
        or not consent.active
        or not consent.scopes.care_record
        or (consent_id is not None and consent_id != consent.consent_id)
    ):
        raise bad_request("active care consent required for this child", consentRequired=True)
    request_id = body.get("requestId")
    if "requestId" in body:
        try:
            parsed = UUID(request_id) if isinstance(request_id, str) else None
        except ValueError:
            parsed = None
        if parsed is None or parsed.version != 4 or str(parsed) != request_id.lower():
            raise bad_request("requestId must be a UUID v4")
        request_id = str(parsed)
    return 201, req.store.start_visit(child, req.worker, consent, request_id=request_id)


def get_visit(req):
    visit = req.store.get_visit(req.params["visit_id"])
    if visit.facility_id == req.worker.facility_id:
        return _present(visit, _Names(req.store))
    if (
        req.worker.role.value in ("MO", "DOCTOR")
        and visit.referral
        and visit.referral.to_facility_id == req.worker.facility_id
        and visit.status in (VisitStatus.ASSESSED, VisitStatus.CLOSED)
    ):
        return _referral_detail(visit, _Names(req.store))
    raise forbidden("visit belongs to another facility")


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


def read_aloud(req):
    """Authenticated playback for consent, replay and family instructions. No visit mutation."""
    import base64

    from saans.outputs.speech import MAX_POLLY_CHARS, reply_audio

    body = req.json_object()
    text, language = body.get("text"), body.get("language")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_POLLY_CHARS:
        raise bad_request(f"text must contain 1 to {MAX_POLLY_CHARS} characters")
    if language not in ("hi", "en"):
        raise bad_request("language must be en or hi")
    try:
        audio = reply_audio(text, language)
    except Exception:
        audio = None
    if not audio:
        raise ApiError(503, "VOICE_UNAVAILABLE", "Amazon Polly is unavailable")
    return {"audioBase64": base64.b64encode(audio).decode()}


def cloud_talk(req):
    # Separate route so old deployments cannot silently use a different speech provider.
    return talk(req, cloud=True)


def talk(req, *, cloud=False):
    """One turn of the talking agent: typed or spoken words in, Didi's reply (text and voice) out."""
    import base64
    import binascii

    started = time.monotonic()
    visit = _intake_visit(req)

    from saans.agents.talk import DECIDED_BY, LANGUAGES, TalkFailed, run_talk_turn
    from saans.chat.config import get_chat_client
    from saans.models.enums import Speaker
    from saans.models.events import TurnEvent
    from saans.outputs.speech import reply_audio
    from saans.stt import AudioError, check_wav, get_transcriber

    body = req.body if req.body is not None else {}
    if not isinstance(body, dict):
        raise bad_request("a JSON object body is required")
    text = body.get("text")
    if text is not None and (not isinstance(text, str) or not text.strip()):
        raise bad_request("text must be a non-empty string")
    language = body.get("language")
    if language is not None and language not in LANGUAGES:
        raise bad_request("language must be en or hi")
    heard_event_id = body.get("heardEventId")
    if heard_event_id is not None and (
        not isinstance(heard_event_id, str) or not heard_event_id.strip() or len(heard_event_id) > 128
    ):
        raise bad_request("heardEventId must be a non-empty event ID")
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
    if "replyAudio" in body and not isinstance(body["replyAudio"], bool):
        raise bad_request("replyAudio must be true or false")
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
            recognizer = get_transcriber(require_gnani=True) if cloud else get_transcriber()
            heard = recognizer.transcribe(wav, language or visit.intake.language)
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
    except Exception as e:  # noqa: BLE001 - no model, no conversation: say so
        logging.getLogger(__name__).warning("chat client unavailable", exc_info=True)
        raise ApiError(503, "CHAT_UNAVAILABLE", f"The conversation model is not available: {e}") from e

    edits: list[EditEvent] = []

    def apply_finding(fact, value):
        edit = _write_finding(visit, fact, value, FindingSource.AGENT_SUGGESTED_CONFIRMED, DECIDED_BY)
        if edit:
            edits.append(edit)

    try:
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
            heard_event_id=heard_event_id,
        )
    except TalkFailed as e:
        # Nothing from this turn is saved; the app shows the error and the same words can be sent again.
        status = 503 if e.code == "CHAT_UNAVAILABLE" else 502
        raise ApiError(status, e.code, e.message, {"transcript": transcript}) from e
    if text:
        if visit.complaint is None:
            visit.complaint = Complaint(transcript=text, language=visit.intake.language)
        else:
            visit.complaint.transcript = f"{visit.complaint.transcript}\n{text}"
    audio_key = _keep_audio(req, visit, wav) if wav else None
    for event in result.events:
        if wav and isinstance(event, TurnEvent) and event.speaker == Speaker.CAREGIVER:
            event.audio_key = audio_key
            event.stt_confidence = stt_confidence
    events = [*result.events, *edits]
    decisions = [(event_id, status, DECIDED_BY) for event_id, status in result.decisions]
    if result.done and visit.status == VisitStatus.INTAKE:
        req.store.set_status(
            visit, VisitStatus.EXAM, by=req.worker.worker_id, events=events, decisions=decisions
        )
    else:
        req.store.save_visit(visit, events=events, decisions=decisions)

    reply = result.reply
    reply_text = (reply.text_hi if result.language == "hi" else reply.text_en) if reply else None
    tts_started = time.monotonic()
    audio = None
    audio_error = None
    if reply_text and body.get("replyAudio") is not False:
        try:
            audio = reply_audio(reply_text, result.language)
            if not audio:
                audio_error = "no voice service is configured"
        except Exception as e:  # noqa: BLE001 - the reply is saved; report the voice failure explicitly
            logging.getLogger(__name__).warning("reply voice failed", exc_info=True)
            audio_error = f"voice failed: {type(e).__name__}"
    tts_ms = int((time.monotonic() - tts_started) * 1000)
    return {
        "visit": _present(visit, _Names(req.store)),
        "language": result.language,
        "transcript": transcript,
        "heard": True,
        "reply": {"eventId": reply.event_id, "text": reply_text} if reply else None,
        "replyAudioBase64": base64.b64encode(audio).decode() if audio else None,
        "replyAudioError": audio_error,
        "understood": result.understood,
        "missing": result.missing,
        "done": result.done,
        "timings": {
            "sttMs": stt_ms,
            "chatMs": result.chat_ms,
            "ttsMs": tts_ms,
            "totalMs": int((time.monotonic() - started) * 1000),
        },
        "error": None,
    }


def _keep_audio(req, visit, wav: bytes) -> str | None:
    """Store the recording only when the caregiver consented to audio recording."""
    import os

    bucket = os.environ.get("OUTPUT_BUCKET")
    if not bucket or not visit.consent_id:
        return None
    consent = req.store.latest_child_consent(visit.caregiver_id, visit.child_id)
    if not (
        consent
        and consent.consent_id == visit.consent_id
        and consent.active
        and consent.scopes.care_record
        and consent.scopes.audio_recording
    ):
        return None
    import boto3

    from saans.ids import new_id

    key = f"visits/{visit.visit_id}/turns/{new_id()}.wav"
    boto3.client("s3").put_object(Bucket=bucket, Key=key, Body=wav, ContentType="audio/wav")
    return key


def _write_finding(visit, label, value, source, event_by) -> EditEvent | None:
    """Stage the audit entry until the versioned visit write succeeds."""
    name, old, new = F.set_finding(visit.findings, label, value, source, event_by)
    visit.intake.missing_facts = visit.findings.missing(visit.age_months)
    if old != new:
        return EditEvent(visit_id=visit.visit_id, field=name, from_value=old, to_value=new, by=event_by)
    return None


def decide_suggestion(req):
    body = req.json_object()
    status = _enum(SuggestionStatus, body.get("decision"), "decision")
    if status == SuggestionStatus.SUGGESTED:
        raise bad_request("decision must be CONFIRMED or DISMISSED")
    visit = _editable_visit(req)
    event_id = req.params["event_id"]
    suggestion = next(
        (e for e in req.store.events(visit.visit_id, EventType.SUGGESTION) if e.event_id == event_id), None
    )
    if suggestion is None:
        raise not_found(f"suggestion {event_id}")
    if suggestion.status == status:
        return visit
    if suggestion.status != SuggestionStatus.SUGGESTED:
        raise Conflict("suggestion already decided")
    edit = None
    if status == SuggestionStatus.CONFIRMED:
        from saans.agents.evidence import grounded_quote
        from saans.models.enums import Speaker

        if suggestion.label not in visit.findings.missing(visit.age_months):
            raise Conflict("The finding is no longer pending. Review the saved exam.")
        source = next((
            turn for turn in req.store.events(visit.visit_id, EventType.TURN)
            if turn.event_id == suggestion.turn_ref and turn.speaker == Speaker.CAREGIVER
        ), None)
        if source is None or not grounded_quote(
            source.text_en or source.text_hi, suggestion.quote, suggestion.label, suggestion.value
        ):
            raise bad_request("The original answer does not support this suggestion. Record it manually.")
        edit = _write_finding(
            visit,
            suggestion.label,
            suggestion.value,
            FindingSource.AGENT_SUGGESTED_CONFIRMED,
            req.worker.worker_id,
        )
    req.store.save_visit(
        visit, events=[edit] if edit else [], decisions=[(event_id, status, req.worker.worker_id)]
    )
    return visit


def patch_findings(req):
    body = req.json_object()
    if "value" not in body:
        raise bad_request("value is required")
    source = _enum(FindingSource, body.get("source"), "source")
    visit = _local_visit(req)
    head, sub = F.parse_label(body.get("field"))
    value = F.coerce(head, sub, body["value"])
    existing = F.current_measurement(visit.findings, head, sub)
    unchanged = (
        existing is not None
        and existing.value == value
        and existing.source == source
        and existing.by == req.worker.worker_id
    )
    _check_version(req, visit, unchanged=unchanged)
    _ensure_editable(visit)
    if unchanged:
        # Replaying the write must preserve the original measurement timestamp and version.
        return visit
    edit = _write_finding(visit, body.get("field"), value, source, req.worker.worker_id)
    req.store.save_visit(visit, events=[edit] if edit else [])
    return visit


class _UnavailableWriter:
    """The chat model could not be configured: every slip call fails with that reason, so the slip is saved as
    failed with it (never written by another model or a template)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        self.model_id = "unavailable"

    def generate(self, *args, **kwargs):
        from saans.chat import ChatError

        raise ChatError(self.reason)


def _slip_writer():
    """The conversation's chat model writes the slip (swappable via CHAT_PROVIDER / CHAT_MODEL)."""
    from saans.chat.adapter import ChatModelAdapter
    from saans.chat.config import get_chat_client

    try:
        return ChatModelAdapter(get_chat_client())
    except Exception as e:  # noqa: BLE001
        logging.getLogger(__name__).warning("chat client unavailable for the slip", exc_info=True)
        return _UnavailableWriter(f"chat model not available: {e}")


def _clinical_client():
    """MedGemma straight from SageMaker; None when not connected (the result says so)."""
    from saans.llm.factory import get_clinical_client

    try:
        return get_clinical_client()
    except Exception as e:  # noqa: BLE001 - configured but cannot start: report it as a failed opinion
        logging.getLogger(__name__).warning("MedGemma client unavailable", exc_info=True)
        return _UnavailableWriter(f"MedGemma client could not start: {type(e).__name__}: {e}")


def assess(req):
    from saans.agents.assessment import default_deps, run_assessment

    visit = _own_visit(req)
    if visit.status == VisitStatus.ASSESSED:
        return _present(visit, _Names(req.store))
    if visit.status in (VisitStatus.CLOSED, VisitStatus.ABANDONED):
        raise bad_request(f"visit is {visit.status.value}")
    child = req.store.get_child(visit.child_id)
    started = time.monotonic()
    writer, clinical = _slip_writer(), _clinical_client()
    try:
        events = req.store.events(visit.visit_id)
        result = run_assessment(
            visit,
            child,
            writer,
            clinical=clinical,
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
        names = _Names(req.store)
        origin = names.facility(visit.facility_id)
        target = origin and origin.referral_facility_id
        if target and target != visit.facility_id and names.facility(target):
            visit.referral = Referral(to_facility_id=target)
        else:
            # Preserve the result, including urgent rules, without claiming a handover took place.
            visit.referral_routing = "UNRESOLVED"
            logging.getLogger(__name__).warning("Referral destination unresolved, no referral sent")
    visit.follow_up = visit.plan_follow_up()
    a = result.assessment
    audit = AgentRunEvent(
        visit_id=visit.visit_id,
        agent=AgentName.ASSESSMENT,
        model_id=a.model_id,
        prompt_version=a.prompt_version,
        latency_ms=a.latency_ms if a.latency_ms is not None else int((time.monotonic() - started) * 1000),
    )
    req.store.set_status(visit, VisitStatus.ASSESSED, by=req.worker.worker_id, events=[audit])
    return _present(visit, _Names(req.store))


def retry_slip(req):
    """Retry a failed slip or add English to an open legacy visit. The class never changes."""
    from saans.agents.assessment import SLIP_PROMPT_VERSION, default_deps, run_rules, write_slip

    visit = _own_visit(req)
    if visit.status != VisitStatus.ASSESSED or visit.assessment is None or visit.rules is None:
        raise bad_request("only an assessed, open visit can have its slip written again")
    a = visit.assessment
    if a.has_verified_slip() and a.family_en and not a.outputs_error:
        return _present(visit, _Names(req.store))
    if a.slip_status == "not_applicable":
        raise bad_request("no slip is written for a child outside the protocol")
    child = req.store.get_child(visit.child_id)
    rules, snapshot = run_rules(visit, child)
    if snapshot.risk_class != visit.rules.risk_class:
        raise ApiError(409, "CONFLICT", "The findings no longer match the saved class. Reload the visit.")
    started = time.monotonic()
    writer = _slip_writer()
    deps = default_deps()
    slip = write_slip(
        visit,
        child,
        rules,
        writer,
        guardrail=deps.get("guardrail"),
        guardrail_unavailable=deps.get("guardrail_unavailable", False),
        speech=deps.get("speech"),
    )
    if a.has_verified_slip() and slip["slip_status"] != "ok":
        # A failed regeneration must not erase a previously validated handover.
        raise ApiError(502, "SLIP_UNAVAILABLE", slip["slip_error"] or "Slip generation failed")
    outputs = slip.pop("outputs")
    for key, value in slip.items():
        setattr(a, key, value)
    visit.outputs = outputs
    a.prompt_version = SLIP_PROMPT_VERSION
    a.fallback_used = False
    a.model_id = getattr(writer, "model_id", a.model_id)
    a.latency_ms = int((time.monotonic() - started) * 1000)
    audit = AgentRunEvent(
        visit_id=visit.visit_id,
        agent=AgentName.ASSESSMENT,
        model_id=a.model_id,
        prompt_version=a.prompt_version,
        latency_ms=a.latency_ms,
        error=a.slip_error or a.outputs_error,
    )
    req.store.save_visit(visit, events=[audit])
    return _present(visit, _Names(req.store))


def set_status(req):
    status = _enum(VisitStatus, req.json_object().get("status"), "status")
    visit = _own_visit(req)
    if visit.status == status:
        return visit
    if visit.status in (VisitStatus.CLOSED, VisitStatus.ABANDONED) or status == VisitStatus.ASSESSED:
        raise bad_request("invalid visit transition")
    if (visit.status == VisitStatus.ASSESSED) != (status == VisitStatus.CLOSED):
        raise bad_request("only an assessed visit can be closed")
    return req.store.set_status(visit, status, by=req.worker.worker_id)


# --- MO board, review, follow-ups ---


def board(req):
    facility_id = _local_facility(req)
    names = _Names(req.store)
    return [
        _board_row(v, names)
        for v in req.store.referral_board(facility_id, req.query_date())
        if v.referral
        and v.referral.to_facility_id == facility_id
        and v.status in (VisitStatus.ASSESSED, VisitStatus.CLOSED)
    ]


def received(req):
    visit = _referral(req)
    if visit.referral.received_at or visit.mo_review:
        return _referral_detail(visit, _Names(req.store))
    return _referral_detail(req.store.mark_received(visit, req.worker.worker_id), _Names(req.store))


def mo_review(req):
    visit = _referral(req)
    if visit.mo_review:
        raise bad_request("review already recorded")
    body = req.json_object()
    review = MoReview(
        mo_worker_id=req.worker.worker_id,
        diagnosis=_enum(MoDiagnosis, body.get("diagnosis"), "diagnosis"),
        disposition=_enum(MoDisposition, body.get("disposition"), "disposition"),
        note=body.get("note"),
    )
    return _referral_detail(req.store.record_mo_review(visit, review), _Names(req.store))


def follow_ups(req):
    facility_id = _local_facility(req)
    names = _Names(req.store)
    cutoff = req.query_date()
    return [
        _follow_up_row(v, names)
        for v in req.store.follow_ups_due(facility_id, cutoff)
        if v.facility_id == facility_id
        and v.follow_up
        and not v.follow_up.done_at
        and v.follow_up.due_date <= cutoff
    ]


def record_follow_up(req):
    visit = _own_visit(req)
    if visit.follow_up and visit.follow_up.done_at:
        raise bad_request("follow-up already recorded")
    outcome = _enum(FollowUpOutcome, req.json_object().get("outcome"), "outcome")
    saved = req.store.record_follow_up(visit, outcome, req.worker.worker_id)
    return saved.model_dump(
        mode="json",
        by_alias=True,
        exclude_none=True,
        include={"visit_id": True, "version": True, "follow_up": {"due_date", "done_at", "outcome"}},
    )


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
    ("POST", "/visits/{visit_id}/talk", talk, False),
    ("POST", "/visits/{visit_id}/talk/voice", cloud_talk, False),
    ("POST", "/voice/polly", read_aloud, False),
    ("POST", "/visits/{visit_id}/suggestions/{event_id}", decide_suggestion, False),
    ("PATCH", "/visits/{visit_id}/findings", patch_findings, False),
    ("POST", "/visits/{visit_id}/assess", assess, False),
    ("POST", "/visits/{visit_id}/slip", retry_slip, False),
    ("POST", "/visits/{visit_id}/status", set_status, False),
    ("GET", "/board", board, True),
    ("GET", "/analytics/district", district_summary, True),
    ("POST", "/visits/{visit_id}/received", received, True),
    ("POST", "/visits/{visit_id}/mo-review", mo_review, True),
    ("GET", "/follow-ups", follow_ups, False),
    ("POST", "/visits/{visit_id}/follow-up", record_follow_up, False),
]
