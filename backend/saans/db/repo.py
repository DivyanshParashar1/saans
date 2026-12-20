"""Every read and write the app and agents make, one method per access pattern (docs/DATA_MODEL.md §5)."""

from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError
from pydantic import TypeAdapter

from saans.db import tables as T
from saans.db.codec import from_item, plain, to_item
from saans.history import derived_conditions, summarize
from saans.ids import new_id, today, utcnow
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
_Decision = tuple[str, SuggestionStatus, str]


class NotFound(LookupError):
    pass


class Conflict(RuntimeError):
    """The item changed since it was read (optimistic lock) or already exists."""


class AnalyticsUnavailable(RuntimeError):
    """District reporting could not obtain a complete set of rows."""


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
        item = self._t(spec).get_item(Key=key, ConsistentRead=True).get("Item")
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

    # --- district reporting (aggregate responses only) ---

    def district_facilities(self, state: str, district: str) -> list[str]:
        """Read only the small facility directory. Never scan visits or families."""

        def normalized(value: str) -> str:
            return " ".join(value.split()).casefold()

        state, district = normalized(state), normalized(district)
        if not state or not district:
            return []
        facilities = set()
        table = self._t(T.FACILITIES)
        start = None
        while True:
            page = table.scan(
                ProjectionExpression="facilityId, #place.#state, #place.#district",
                ExpressionAttributeNames={"#place": "place", "#state": "state", "#district": "district"},
                ConsistentRead=True,
                **({"ExclusiveStartKey": start} if start else {}),
            )
            for item in page["Items"]:
                place = item.get("place", {})
                if (
                    normalized(place.get("state", "")) == state
                    and normalized(place.get("district", "")) == district
                ):
                    facilities.add(item["facilityId"])
            start = page.get("LastEvaluatedKey")
            if not start:
                return sorted(facilities)

    def district_visits(self, facility_id: str, start: date, end: date) -> list[dict]:
        """Inclusive local visit dates. Fetch no free text, clinical notes or patient names."""
        return self._query_all(
            self._t(T.VISITS),
            IndexName="byFacilityDate",
            KeyConditionExpression=Key("facilityId").eq(facility_id)
            & Key("visitDate").between(start.isoformat(), end.isoformat()),
            FilterExpression=Attr("status").is_in(["ASSESSED", "CLOSED"]),
            ProjectionExpression=(
                "visitId, facilityId, childId, caregiverId, visitDate, #status, #rules.riskClass, "
                "referral.#status, referral.receivedAt, moReview.reviewedAt, followUp.dueDate, followUp.doneAt"
            ),
            ExpressionAttributeNames={"#status": "status", "#rules": "rules"},
        )

    def caregiver_places(self, ids: set[str]) -> dict[str, dict]:
        """Fetch only geography in batches. Distinguish missing rows from throttled reads."""
        places = {}
        name = T.CAREGIVERS.physical(self._stage)
        keys = [{"caregiverId": value} for value in sorted(ids)]
        for offset in range(0, len(keys), 100):
            pending = keys[offset : offset + 100]
            for attempt in range(5):
                if attempt:
                    time.sleep(0.025 * 2 ** (attempt - 1))
                response = self._db.batch_get_item(
                    RequestItems={
                        name: {
                            "Keys": pending,
                            "ProjectionExpression": "caregiverId, #place.#state, #place.#district, #place.#block, #place.#village",
                            "ExpressionAttributeNames": {
                                "#place": "place",
                                "#state": "state",
                                "#district": "district",
                                "#block": "block",
                                "#village": "village",
                            },
                        }
                    }
                )
                for item in response.get("Responses", {}).get(name, []):
                    places[item["caregiverId"]] = item.get("place", {})
                pending = response.get("UnprocessedKeys", {}).get(name, {}).get("Keys", [])
                if not pending:
                    break
            if pending:
                raise AnalyticsUnavailable("Incomplete district geography data")
        return places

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

    def latest_child_consent(self, caregiver_id: str, child_id: str) -> Consent | None:
        """Latest decision for this child, including a refusal or withdrawal.

        A sibling's more recent registration does not supersede this child's consent.
        Never fall back to an older grant if the latest one has been withdrawn.
        """
        items = self._query_all(
            self._t(T.CONSENTS),
            KeyConditionExpression=Key("caregiverId").eq(caregiver_id),
            FilterExpression=Attr("childIds").contains(child_id),
            ConsistentRead=True,
        )
        return max(
            (from_item(Consent, item) for item in items),
            key=lambda consent: (consent.given_at, consent.consent_id),
            default=None,
        )

    def withdraw_consent(self, caregiver_id: str, consent_id: str, at: datetime | None = None) -> Consent:
        c = self.get_consent(caregiver_id, consent_id)
        c.withdrawn_at = at or utcnow()
        return self.put_consent(c)

    # --- visits (4: start, 5-8: intake/exam/assessment) ---

    def start_visit(
        self,
        child: Child,
        worker: HealthWorker,
        consent: Consent | None = None,
        on: date | None = None,
        *,
        request_id: str | None = None,
    ) -> Visit:
        if consent and (
            consent.caregiver_id != child.caregiver_id
            or child.child_id not in consent.child_ids
            or not consent.active
            or not consent.scopes.care_record
        ):
            consent = None
        on = on or today()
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
        event = StatusEvent(visit_id=v.visit_id, to_status=VisitStatus.INTAKE, by=worker.worker_id)
        if request_id is not None:
            return self._start_once(v, event, request_id)
        self.save_visit(v)
        self.add_event(event)
        return v

    def _start_once(self, visit: Visit, event: StatusEvent, request_id: str) -> Visit:
        """Atomically reserve the worker's retry key, visit and initial status.

        Retry markers use a separate partition outside the ULID visit namespace.
        Store only the pointer so a replay always reads the latest authorized visit.
        """
        events = self._t(T.VISIT_EVENTS)
        key = {"visitId": f"START#{request_id}", "sk": visit.worker_id}

        def replay() -> Visit | None:
            marker = events.get_item(Key=key, ConsistentRead=True).get("Item")
            if marker is None:
                return None
            saved = self.get_visit(marker["createdVisitId"])
            for attr in ("worker_id", "facility_id", "child_id", "caregiver_id", "consent_id"):
                if getattr(visit, attr) != getattr(saved, attr):
                    raise Conflict("requestId already used for another visit")
            return saved

        if saved := replay():
            return saved
        visit.version = 1
        self._touch(visit)

        def insert(table, item):
            return {
                "Put": {
                    "TableName": table.name,
                    "Item": item,
                    "ConditionExpression": "attribute_not_exists(visitId)",
                }
            }

        try:
            self._db.meta.client.transact_write_items(
                TransactItems=[
                    insert(events, {**key, "createdVisitId": visit.visit_id}),
                    insert(self._t(T.VISITS), to_item(visit)),
                    insert(events, to_item(event, sk=event.sk)),
                ]
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") == "TransactionCanceledException":
                if saved := replay():
                    return saved
            raise
        return visit

    def get_visit(self, visit_id: str) -> Visit:
        return self._get(T.VISITS, Visit, visitId=visit_id)

    def save_visit(
        self,
        v: Visit,
        *,
        events: Sequence[VisitEvent] = (),
        decisions: Sequence[_Decision] = (),
        refresh_history: bool = False,
    ) -> Visit:
        """One optimistic write, including any audit records and pending-chip decisions."""
        expected = v.version
        # Do not advance the caller's version on a cancelled or indeterminate transaction.
        staged = v.model_copy(update={"version": expected + 1, "updated_at": utcnow()})
        table = self._t(T.VISITS)
        item = to_item(staged)
        try:
            if events or decisions or refresh_history:
                put = {"TableName": table.name, "Item": item}
                if expected:
                    put.update(
                        ConditionExpression="#v = :v",
                        ExpressionAttributeNames={"#v": "version"},
                        ExpressionAttributeValues={":v": expected},
                    )
                else:
                    put["ConditionExpression"] = "attribute_not_exists(visitId)"
                actions = [{"Put": put}, *self._event_actions(v.visit_id, events, decisions)]
                if refresh_history:
                    _, update = self._history_update(staged.child_id, staged)
                    actions.append({"Update": update})
                # The resource's client serializes Python values in transaction items too.
                self._db.meta.client.transact_write_items(TransactItems=actions)
            else:
                cond = Attr("visitId").not_exists() if expected == 0 else Attr("version").eq(expected)
                table.put_item(Item=item, ConditionExpression=cond)
        except ClientError as e:
            cancelled = e.response.get("Error", {}).get("Code") == "TransactionCanceledException"
            conflict = any(
                reason.get("Code") in ("ConditionalCheckFailed", "TransactionConflict")
                for reason in e.response.get("CancellationReasons", [])
            )
            if _conditional_failed(e) or (cancelled and conflict):
                raise Conflict(f"visit {v.visit_id} changed since version {expected}") from e
            raise
        v.version, v.updated_at = staged.version, staged.updated_at
        return v

    def _event_actions(self, visit_id: str, events: Sequence[VisitEvent], decisions: Sequence[_Decision]):
        table = self._t(T.VISIT_EVENTS).name
        for event in events:
            if event.visit_id != visit_id:
                raise ValueError("event belongs to a different visit")
            yield {
                "Put": {
                    "TableName": table,
                    "Item": to_item(event, sk=event.sk),
                    "ConditionExpression": "attribute_not_exists(sk)",
                }
            }
        for event_id, status, by in decisions:
            if status not in (SuggestionStatus.CONFIRMED, SuggestionStatus.DISMISSED):
                raise ValueError("decision must be CONFIRMED or DISMISSED")
            yield {
                "Update": {
                    "TableName": table,
                    "Key": {"visitId": visit_id, "sk": f"{EventType.SUGGESTION.value}#{event_id}"},
                    "UpdateExpression": "SET #s = :s, decidedBy = :b, decidedAt = :t",
                    "ConditionExpression": "#s = :pending",
                    "ExpressionAttributeNames": {"#s": "status"},
                    "ExpressionAttributeValues": {
                        ":s": status.value,
                        ":pending": SuggestionStatus.SUGGESTED.value,
                        ":b": by,
                        ":t": utcnow().isoformat(),
                    },
                }
            }

    def set_status(
        self,
        v: Visit,
        status: VisitStatus,
        by: str | None = None,
        *,
        events: Sequence[VisitEvent] = (),
        decisions: Sequence[_Decision] = (),
    ) -> Visit:
        transition = StatusEvent(visit_id=v.visit_id, from_status=v.status, to_status=status, by=by)
        staged = v.model_copy(update={"status": status})
        if status in (VisitStatus.CLOSED, VisitStatus.ABANDONED):
            staged.completed_at = utcnow()
        self.save_visit(
            staged,
            events=[*events, transition],
            decisions=decisions,
            refresh_history=status == VisitStatus.CLOSED,
        )
        v.status, v.completed_at = staged.status, staged.completed_at
        v.version, v.updated_at = staged.version, staged.updated_at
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

    def _history_update(
        self, child_id: str, staged: Visit | None = None, now: datetime | None = None
    ) -> tuple[Child, dict]:
        """Build a conditional child update for the same transaction as the visit."""
        child = self.get_child(child_id)
        expected = to_item(child)["updatedAt"]
        prior = child.history_summary
        visits = {v.visit_id: v for v in self.child_visits(child_id)}
        # The byChild GSI can lag both this write and a preceding close or review.
        if staged is not None:
            visits[staged.visit_id] = staged
        for brief in prior.recent:
            row = visits.get(brief.visit_id)
            if (
                row is None
                or row.rules is None
                or (brief.diagnosis and not row.mo_review)
                or (brief.outcome and not (row.follow_up and row.follow_up.outcome))
            ):
                latest = self.get_visit(brief.visit_id)
                if latest.child_id != child_id:
                    raise Conflict("child history needs reconciliation")
                visits[brief.visit_id] = latest
        summary = summarize(visits.values(), now or utcnow())
        if summary.visit_count < prior.visit_count or summary.admissions < prior.admissions:
            raise Conflict("child history index is still catching up")
        child.history_summary = summary
        for cond in derived_conditions(visits.values()):
            child.add_condition(cond)
        self._touch(child)
        item = to_item(child)
        return child, {
            "TableName": self._t(T.CHILDREN).name,
            "Key": {"childId": child_id},
            "UpdateExpression": "SET historySummary = :history, #conditions = :conditions, updatedAt = :now",
            "ConditionExpression": "updatedAt = :expected",
            "ExpressionAttributeNames": {"#conditions": "conditions"},
            "ExpressionAttributeValues": {
                ":history": item["historySummary"],
                ":conditions": item["conditions"],
                ":now": item["updatedAt"],
                ":expected": expected,
            },
        }

    def refresh_child_history(self, child_id: str, now: datetime | None = None) -> Child:
        """Reconcile existing child history without overwriting concurrent child edits."""
        child, update = self._history_update(child_id, now=now)
        try:
            self._db.meta.client.transact_write_items(TransactItems=[{"Update": update}])
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "TransactionCanceledException":
                raise Conflict("child history changed during reconciliation") from exc
            raise
        return child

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

    def mark_received(self, visit_id: str | Visit, by: str) -> Visit:
        v = self.get_visit(visit_id) if isinstance(visit_id, str) else visit_id
        if v.referral is None:
            raise ValueError("visit has no referral")
        if v.referral.received_at or v.mo_review:
            return v
        v.referral.status = ReferralStatus.RECEIVED
        v.referral.received_at = utcnow()
        v.referral.to_worker_id = v.referral.to_worker_id or by
        return self.save_visit(v)

    def record_mo_review(self, visit_id: str | Visit, review: MoReview) -> Visit:
        v = self.get_visit(visit_id) if isinstance(visit_id, str) else visit_id
        if v.mo_review:
            raise Conflict("review already recorded")
        staged = v.model_copy(deep=True, update={"mo_review": review})
        if staged.referral and staged.referral.status in (ReferralStatus.SENT, ReferralStatus.RECEIVED):
            staged.referral.status = ReferralStatus.ARRIVED
        self.save_visit(staged, refresh_history=True)
        v.mo_review, v.referral = staged.mo_review, staged.referral
        v.version, v.updated_at = staged.version, staged.updated_at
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

    def record_follow_up(self, visit_id: str | Visit, outcome: FollowUpOutcome, by: str) -> Visit:
        v = self.get_visit(visit_id) if isinstance(visit_id, str) else visit_id
        if v.follow_up is None:
            raise ValueError("visit has no follow-up planned")
        if v.follow_up.done_at:
            raise Conflict("follow-up already recorded")
        follow_up = v.follow_up.model_copy(
            update={"outcome": outcome, "done_at": utcnow(), "by_worker_id": by}
        )
        staged = v.model_copy(update={"follow_up": follow_up})
        self.save_visit(staged, refresh_history=True)
        v.follow_up = follow_up
        v.version, v.updated_at = staged.version, staged.updated_at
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
        items = self._query_all(self._t(T.VISIT_EVENTS), KeyConditionExpression=cond, ConsistentRead=True)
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
