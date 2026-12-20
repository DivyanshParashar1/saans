"""Atomic replay keys for registration. Never deduplicate people by name or phone."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID

from botocore.exceptions import ClientError

from saans.db import tables as T
from saans.db.codec import to_item
from saans.db.repo import Conflict, Store
from saans.models.people import Caregiver, Child, Consent, HealthWorker


def save_registration(store: Store, worker: HealthWorker, body: dict, record: Caregiver | Child | Consent):
    """Reserve a request ID in the same transaction as its registration write.

    The caller has already checked facility, parent and child scope. The request
    fingerprint excludes generated IDs and timestamps, so replays can compare
    the submitted data even after the record has been edited.
    """
    if isinstance(record, Caregiver):
        spec, created_id = T.CAREGIVERS, record.caregiver_id
    elif isinstance(record, Child):
        spec, created_id = T.CHILDREN, record.child_id
    else:
        spec, created_id = T.CONSENTS, record.consent_id

    mutations = []
    if "requestId" in body:
        raw = body["requestId"]
        try:
            parsed = UUID(raw) if isinstance(raw, str) else None
        except ValueError:
            parsed = None
        if parsed is None or parsed.version != 4 or str(parsed) != raw.lower():
            raise ValueError("requestId must be a UUID v4")
        # The stream handler excludes START# metadata from training copies.
        key = {"visitId": f"START#REG#{spec.name}#{parsed}", "sk": worker.worker_id}
        markers = store._t(T.VISIT_EVENTS)
        payload = {k: v for k, v in body.items() if k != "requestId"}
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

        def replay():
            saved = markers.get_item(Key=key, ConsistentRead=True).get("Item")
            if not saved:
                return None
            if saved["facilityId"] != worker.facility_id or saved["fingerprint"] != digest:
                raise Conflict("requestId already used for another registration")
            existing = saved["createdId"]
            if isinstance(record, Caregiver):
                result = store.get_caregiver(existing)
                if result.registered_at_facility_id != worker.facility_id:
                    raise Conflict("caregiver is no longer at this facility")
                return result
            if isinstance(record, Child):
                child = store.get_child(existing)
                if child.home_facility_id != worker.facility_id or child.caregiver_id != record.caregiver_id:
                    raise Conflict("child registration changed")
                return child
            consent = store.get_consent(record.caregiver_id, existing)
            if not consent.active or any(
                store.latest_child_consent(record.caregiver_id, cid) != consent for cid in consent.child_ids
            ):
                raise Conflict("consent withdrawn or superseded")
            return consent

        if previous := replay():
            return previous
        mutations.append(
            {
                "Put": {
                    "TableName": markers.name,
                    "Item": {
                        **key,
                        "createdId": created_id,
                        "facilityId": worker.facility_id,
                        "fingerprint": digest,
                    },
                    "ConditionExpression": "attribute_not_exists(visitId)",
                }
            }
        )
    elif isinstance(record, Caregiver):
        return store.put_caregiver(record)
    elif isinstance(record, Child):
        return store.put_child(record)

    store._touch(record)
    mutations.append(
        {
            "Put": {
                "TableName": store._t(spec).name,
                "Item": to_item(record),
                "ConditionExpression": f"attribute_not_exists({spec.pk})",
            }
        }
    )
    if isinstance(record, Consent):
        # Never rewrite an entire stale caregiver while attaching a new consent.
        mutations.append(
            {
                "Update": {
                    "TableName": store._t(T.CAREGIVERS).name,
                    "Key": {"caregiverId": record.caregiver_id},
                    "UpdateExpression": "SET activeConsentId = :id, updatedAt = :at",
                    "ConditionExpression": "registeredAtFacilityId = :facility",
                    "ExpressionAttributeValues": {
                        ":id": record.consent_id,
                        ":at": record.updated_at.isoformat(),
                        ":facility": worker.facility_id,
                    },
                }
            }
        )
    try:
        store._db.meta.client.transact_write_items(TransactItems=mutations)
    except ClientError as exc:
        if "requestId" in body and exc.response["Error"]["Code"] == "TransactionCanceledException":
            if previous := replay():
                return previous
        raise
    return record
