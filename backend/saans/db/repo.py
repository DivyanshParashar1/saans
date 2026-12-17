"""Every read and write the app and agents make, one method per access pattern (docs/DATA_MODEL.md §5)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError
from pydantic import TypeAdapter

from saans.db import tables as T
from saans.db.codec import from_item, plain, to_item
from saans.history import derived_conditions, summarize
from saans.ids import new_id, utcnow
from saans.models.enums import (
    EventType,
    FollowUpOutcome,
    ReferralStatus,
    SuggestionStatus,
    VisitStatus,
    WorkerRole,
)
from saans.models.events import StatusEvent, VisitEvent
from saans.models.people import Caregiver, Child, Consent, Facility, HealthWorker, normalize_phone
from saans.models.visit import MoReview, Visit

_EVENT = TypeAdapter(VisitEvent)


class NotFound(LookupError):
    pass


class Conflict(RuntimeError):
    """The item changed since it was read (optimistic lock) or already exists."""


def _conditional_failed(e: ClientError) -> bool:
    return e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


class Store:
    def __init__(self, resource: Any = None, stage: str | None = None, region: str | None = None):
        self._db = resource or boto3.resource("dynamodb", region_name=region)
        self._stage = stage
        self._tables: dict[str, Any] = {}

    def _t(self, spec: T.TableSpec):
        if spec.name not in self._tables:
            self._tables[spec.name] = self._db.Table(spec.physical(self._stage))
        return self._tables[spec.name]

    @staticmethod
    def _query_all(table, **kw) -> list[dict]:
        items, start = [], None
        while True:
            page = table.query(**kw, **({"ExclusiveStartKey": start} if start else {}))
            items += page["Items"]
            start = page.get("LastEvaluatedKey")
            if not start or ("Limit" in kw and len(items) >= kw["Limit"]):
                return items

    def _get(self, spec: T.TableSpec, cls, **key):
        item = self._t(spec).get_item(Key=key).get("Item")
        if item is None:
            raise NotFound(f"{spec.name}: {key}")
        return from_item(cls, item)

    @staticmethod
    def _touch(model) -> None:
        model.updated_at = utcnow()

    # --- facilities ---

    def put_facility(self, f: Facility) -> Facility:
        self._touch(f)
        self._t(T.FACILITIES).put_item(Item=to_item(f))
        return f

    def get_facility(self, facility_id: str) -> Facility:
        return self._get(T.FACILITIES, Facility, facilityId=facility_id)

    # --- health workers (1: sign-in) ---

    def put_worker(self, w: HealthWorker) -> HealthWorker:
        self._touch(w)
        self._t(T.HEALTH_WORKERS).put_item(Item=to_item(w))
        return w

    def get_worker(self, worker_id: str) -> HealthWorker:
        return self._get(T.HEALTH_WORKERS, HealthWorker, workerId=worker_id)

    def worker_by_phone(self, phone: str) -> HealthWorker | None:
        items = self._query_all(
            self._t(T.HEALTH_WORKERS),
            IndexName="byPhone",
            KeyConditionExpression=Key("phone").eq(normalize_phone(phone)),
        )
        return from_item(HealthWorker, items[0]) if items else None

    def workers_at(self, facility_id: str, role: WorkerRole | None = None) -> list[HealthWorker]:
        cond = Key("facilityId").eq(facility_id)
        if role:
            cond &= Key("role").eq(role.value)
        items = self._query_all(
            self._t(T.HEALTH_WORKERS), IndexName="byFacility", KeyConditionExpression=cond
        )
        return [from_item(HealthWorker, i) for i in items]

    # --- caregivers and children (2: find child, 3: register) ---

    def put_caregiver(self, c: Caregiver) -> Caregiver:
        self._touch(c)
        self._t(T.CAREGIVERS).put_item(Item=to_item(c))
        return c

    def get_caregiver(self, caregiver_id: str) -> Caregiver:
        return self._get(T.CAREGIVERS, Caregiver, caregiverId=caregiver_id)

    def caregivers_by_phone(self, phone: str) -> list[Caregiver]:
        items = self._query_all(
            self._t(T.CAREGIVERS),
            IndexName="byPhone",
            KeyConditionExpression=Key("phone").eq(normalize_phone(phone)),
        )
        return [from_item(Caregiver, i) for i in items]

    def put_child(self, c: Child) -> Child:
        self._touch(c)
        self._t(T.CHILDREN).put_item(Item=to_item(c))
        return c

    def get_child(self, child_id: str) -> Child:
        return self._get(T.CHILDREN, Child, childId=child_id)

    def children_of(self, caregiver_id: str) -> list[Child]:
        items = self._query_all(
            self._t(T.CHILDREN),
            IndexName="byCaregiver",
            KeyConditionExpression=Key("caregiverId").eq(caregiver_id),
        )
        return [from_item(Child, i) for i in items]

    def find_children(self, phone: str) -> list[tuple[Caregiver, list[Child]]]:
        """The "Find child" screen: everyone registered on this phone, with their children."""
        return [(c, self.children_of(c.caregiver_id)) for c in self.caregivers_by_phone(phone)]

    # --- consents ---

    def put_consent(self, c: Consent) -> Consent:
        self._touch(c)
        self._t(T.CONSENTS).put_item(Item=to_item(c))
        return c

    def get_consent(self, caregiver_id: str, consent_id: str) -> Consent:
        return self._get(T.CONSENTS, Consent, caregiverId=caregiver_id, consentId=consent_id)

    def withdraw_consent(self, caregiver_id: str, consent_id: str, at: datetime | None = None) -> Consent:
        c = self.get_consent(caregiver_id, consent_id)
        c.withdrawn_at = at or utcnow()
        return self.put_consent(c)

    # --- visits (4: start, 5-8: intake/exam/assessment) ---

    def start_visit(
        self, child: Child, worker: HealthWorker, consent: Consent | None = None, on: date | None = None
    ) -> Visit:
        on = on or utcnow().date()
        v = Visit(
            child_id=child.child_id,
            caregiver_id=child.caregiver_id,
            worker_id=worker.worker_id,
            facility_id=worker.facility_id,
            visit_date=on,
            age_months=child.age_months(on),
            consent_id=consent.consent_id if consent else None,
            training_use=bool(consent and consent.allows_training()),
        )
        v.intake.missing_facts = v.findings.missing(v.age_months)
        self.save_visit(v)
        self.add_event(StatusEvent(visit_id=v.visit_id, to_status=VisitStatus.INTAKE, by=worker.worker_id))
        return v

    def get_visit(self, visit_id: str) -> Visit:
        return self._get(T.VISITS, Visit, visitId=visit_id)

    def save_visit(self, v: Visit) -> Visit:
        """Optimistic lock: fails with ``Conflict`` if someone else saved the visit since it was read."""
        expected = v.version
        v.version = expected + 1
        self._touch(v)
        cond = Attr("visitId").not_exists() if expected == 0 else Attr("version").eq(expected)
        try:
            self._t(T.VISITS).put_item(Item=to_item(v), ConditionExpression=cond)
        except ClientError as e:
            v.version = expected
            if _conditional_failed(e):
                raise Conflict(f"visit {v.visit_id} changed since version {expected}") from e
            raise
        return v

    def set_status(self, v: Visit, status: VisitStatus, by: str | None = None) -> Visit:
        old = v.status
        v.status = status
        if status in (VisitStatus.CLOSED, VisitStatus.ABANDONED):
            v.completed_at = utcnow()
        self.save_visit(v)
        self.add_event(StatusEvent(visit_id=v.visit_id, from_status=old, to_status=status, by=by))
        if status == VisitStatus.CLOSED:
            self.refresh_child_history(v.child_id)
        return v

    # --- 9: history ---

    def child_visits(self, child_id: str, limit: int | None = None) -> list[Visit]:
        """Newest first."""
        kw: dict = {
            "IndexName": "byChild",
            "KeyConditionExpression": Key("childId").eq(child_id),
            "ScanIndexForward": False,
        }
        if limit:
            kw["Limit"] = limit
        items = self._query_all(self._t(T.VISITS), **kw)
        return [from_item(Visit, i) for i in items[: limit or None]]

    def refresh_child_history(self, child_id: str, now: datetime | None = None) -> Child:
        """Rebuild ``historySummary`` (and derived conditions) from all the child's visits."""
        child = self.get_child(child_id)
        visits = self.child_visits(child_id)
        child.history_summary = summarize(visits, now or utcnow())
        for cond in derived_conditions(visits):
            child.add_condition(cond)
        return self.put_child(child)

    def worker_visits(self, worker_id: str, since: datetime | None = None) -> list[Visit]:
        cond = Key("workerId").eq(worker_id)
        if since:
            cond &= Key("visitId").gte(new_id(since)[:10])  # ULID time prefix
        items = self._query_all(
            self._t(T.VISITS), IndexName="byWorker", KeyConditionExpression=cond, ScanIndexForward=False
        )
        return [from_item(Visit, i) for i in items]

    # --- 10-11: MO board and review ---

    def referral_board(self, facility_id: str, on: date) -> list[Visit]:
        items = self._query_all(
            self._t(T.VISITS),
            IndexName="byReferralTo",
            KeyConditionExpression=Key("referralTo").eq(f"{facility_id}#{on.isoformat()}"),
        )
        return [from_item(Visit, i) for i in items]

    def mark_received(self, visit_id: str, by: str) -> Visit:
        v = self.get_visit(visit_id)
        if v.referral is None:
            raise ValueError("visit has no referral")
        v.referral.status = ReferralStatus.RECEIVED
        v.referral.received_at = utcnow()
        v.referral.to_worker_id = v.referral.to_worker_id or by
        return self.save_visit(v)

    def record_mo_review(self, visit_id: str, review: MoReview) -> Visit:
        v = self.get_visit(visit_id)
        v.mo_review = review
        if v.referral and v.referral.status in (ReferralStatus.SENT, ReferralStatus.RECEIVED):
            v.referral.status = ReferralStatus.ARRIVED
        self.save_visit(v)
        self.refresh_child_history(v.child_id)
        return v

    # --- 12: follow-ups ---

    def follow_ups_due(self, facility_id: str, on_or_before: date) -> list[Visit]:
        items = self._query_all(
            self._t(T.VISITS),
            IndexName="byFollowUpDue",
            KeyConditionExpression=Key("followUpFacilityId").eq(facility_id)
            & Key("followUpDue").lte(on_or_before.isoformat()),
        )
        return [from_item(Visit, i) for i in items]

    def record_follow_up(self, visit_id: str, outcome: FollowUpOutcome, by: str) -> Visit:
        v = self.get_visit(visit_id)
        if v.follow_up is None:
            raise ValueError("visit has no follow-up planned")
        v.follow_up.outcome = outcome
        v.follow_up.done_at = utcnow()
        v.follow_up.by_worker_id = by
        self.save_visit(v)
        self.refresh_child_history(v.child_id)
        return v

    # --- events ---

    def add_event(self, event) -> None:
        self._t(T.VISIT_EVENTS).put_item(
            Item=to_item(event, sk=event.sk), ConditionExpression=Attr("sk").not_exists()
        )

    def events(self, visit_id: str, type: EventType | None = None) -> list:
        cond = Key("visitId").eq(visit_id)
        if type:
            cond &= Key("sk").begins_with(f"{type.value}#")
        items = self._query_all(self._t(T.VISIT_EVENTS), KeyConditionExpression=cond)
        events = [_EVENT.validate_python(plain(i)) for i in items]
        return sorted(events, key=lambda e: e.event_id)

    def decide_suggestion(self, visit_id: str, event_id: str, status: SuggestionStatus, by: str) -> None:
        """The worker confirmed or dismissed a chip. The decision is the training label."""
        if status == SuggestionStatus.SUGGESTED:
            raise ValueError("decision must be CONFIRMED or DISMISSED")
        try:
            self._t(T.VISIT_EVENTS).update_item(
                Key={"visitId": visit_id, "sk": f"{EventType.SUGGESTION.value}#{event_id}"},
                UpdateExpression="SET #s = :s, decidedBy = :b, decidedAt = :t",
                ConditionExpression=Attr("sk").exists(),
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":s": status.value, ":b": by, ":t": utcnow().isoformat()},
            )
        except ClientError as e:
            if _conditional_failed(e):
                raise NotFound(f"suggestion {event_id}") from e
            raise
