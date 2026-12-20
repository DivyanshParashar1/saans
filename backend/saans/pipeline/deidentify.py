"""Lambda: DynamoDB Streams (``visits``, ``visit_events``, ``consents``) -> de-identified training copy in S3.

Env: ``DATA_BUCKET``, ``HMAC_SECRET_ARN``, ``SAANS_STAGE`` (default ``dev``).
IAM: dynamodb GetItem/Query on the visits, visit_events, children, caregivers, consents tables and
the visits ``byChild`` index; s3 PutObject/DeleteObject on ``training/deidentified/*``;
secretsmanager GetSecretValue on the HMAC secret; stream read access (DescribeStream, GetRecords, ...).
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import date
from typing import Any

import boto3
from boto3.dynamodb.types import TypeDeserializer

from saans.db.codec import plain
from saans.db.repo import NotFound, Store
from saans.models.enums import VisitStatus
from saans.models.people import Consent
from saans.models.visit import Visit
from saans.pipeline.record import build_record, record_key, s3_key

log = logging.getLogger(__name__)

_deserializer = TypeDeserializer()
_TABLE = re.compile(r":table/([^/]+)/stream/")
ELIGIBLE = (VisitStatus.ASSESSED, VisitStatus.CLOSED)

_secret_cache: dict[str, str] = {}
_clients: dict[str, Any] = {}


def _client(name: str):
    if name not in _clients:
        _clients[name] = boto3.client(name)
    return _clients[name]


def _store() -> Store:
    return Store(stage=os.environ.get("SAANS_STAGE", "dev"))


def _secret() -> str:
    arn = os.environ["HMAC_SECRET_ARN"]
    if arn not in _secret_cache:
        _secret_cache[arn] = _client("secretsmanager").get_secret_value(SecretId=arn)["SecretString"]
    return _secret_cache[arn]


def _image(image: dict | None) -> dict[str, Any]:
    return plain({k: _deserializer.deserialize(v) for k, v in (image or {}).items()})


def _source_table(record: dict) -> str:
    m = _TABLE.search(record.get("eventSourceARN", ""))
    if not m:
        raise ValueError(f"cannot tell the source table from {record.get('eventSourceARN')!r}")
    name = m.group(1)
    if name.endswith("-visit_events"):
        return "visit_events"
    if name.endswith("-consents"):
        return "consents"
    if name.endswith("-visits"):
        return "visits"
    raise ValueError(f"unexpected table {name}")


def _put(bucket: str, key: str, record: dict) -> None:
    _client("s3").put_object(
        Bucket=bucket,
        Key=key,
        Body=json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode(),
        ContentType="application/json",
    )


def _delete(bucket: str, key: str) -> None:
    _client("s3").delete_object(Bucket=bucket, Key=key)  # idempotent: no error if absent


def _covered(visit: Visit, consent: Consent | None) -> bool:
    """Require both permission at the visit and the same, still valid decision today."""
    return bool(
        visit.training_use
        and consent
        and visit.consent_id == consent.consent_id
        and visit.caregiver_id == consent.caregiver_id
        and visit.child_id in consent.child_ids
        and consent.scopes.care_record
        and consent.allows_training()
    )


def _rebuild(store: Store, visit_id: str, bucket: str) -> str:
    """Write or remove the training copy of one visit from its current state. Returns what was done."""
    secret = _secret()
    try:
        visit = store.get_visit(visit_id)
    except NotFound:
        return "missing"  # the visit's REMOVE record handles deletion
    key = s3_key(visit.visit_date, record_key(secret, visit.visit_id))
    consent = None
    if visit.training_use and visit.consent_id:
        consent = store.latest_child_consent(visit.caregiver_id, visit.child_id)
    if not _covered(visit, consent):
        _delete(bucket, key)
        return "deleted"
    if visit.status not in ELIGIBLE:
        return "skipped"
    child = store.get_child(visit.child_id)
    caregiver = store.get_caregiver(visit.caregiver_id)
    # Prior visits are part of the exported record too. A newer permission
    # cannot retroactively authorize an old visit or a visit that opted out.
    history = [
        prior
        for prior in store.child_visits(visit.child_id)
        if prior.status in ELIGIBLE and _covered(prior, consent)
    ]
    record = build_record(visit, child, caregiver, store.events(visit.visit_id), history, secret)
    _put(bucket, key, record)
    # Another stream shard can process a withdrawal while this upload is in
    # flight. A consistent read after PUT closes the delete-before-PUT race.
    try:
        latest = store.latest_child_consent(visit.caregiver_id, visit.child_id)
    except Exception:
        _delete(bucket, key)
        raise
    if not _covered(visit, latest):
        _delete(bucket, key)
        return "deleted"
    return "written"


def _reconcile_consent(store: Store, record: dict, bucket: str) -> str:
    """Invalidate training copies even if no further visit event arrives.

    Consent changes never create exports. A REMOVE or a child removed from
    childIds must not make an older grant eligible on this stream event.
    Use a soft withdrawal in the app: only a retained withdrawal keeps that
    decision visible to future independent visit and event rebuilds.
    """
    ddb = record["dynamodb"]
    event = record["eventName"]
    old = Consent.model_validate(_image(ddb["OldImage"])) if event in ("MODIFY", "REMOVE") else None
    new = Consent.model_validate(_image(ddb["NewImage"])) if event in ("INSERT", "MODIFY") else None
    previous = set(old.child_ids) if old else set()
    current = set(new.child_ids) if new else set()
    if not previous and not current:
        return "skipped"

    secret = _secret()
    for child_id in previous | current:
        caregiver_id = new.caregiver_id if child_id in current else old.caregiver_id
        latest = store.latest_child_consent(caregiver_id, child_id)
        if (
            old
            and child_id not in current
            and latest
            and (latest.given_at, latest.consent_id) <= (old.given_at, old.consent_id)
        ):
            latest = None
        for visit in store.child_visits(child_id):
            if visit.caregiver_id == caregiver_id and not _covered(visit, latest):
                _delete(bucket, s3_key(visit.visit_date, record_key(secret, visit.visit_id)))
    return "reconciled"


def _process(store: Store, record: dict, bucket: str) -> str:
    ddb = record["dynamodb"]
    table = _source_table(record)
    if table == "consents":
        return _reconcile_consent(store, record, bucket)
    if table == "visit_events":
        visit_id = (ddb.get("Keys") or {}).get("visitId", {}).get("S", "")
        if visit_id.startswith("START#"):  # Idempotency marker, never a clinical event.
            return "skipped"
        return _rebuild(store, visit_id, bucket)
    if record.get("eventName") == "REMOVE":
        old = _image(ddb.get("OldImage"))
        if not old.get("visitId") or not old.get("visitDate"):
            return "skipped"
        _delete(bucket, s3_key(date.fromisoformat(old["visitDate"]), record_key(_secret(), old["visitId"])))
        return "deleted"
    return _rebuild(store, _image(ddb.get("NewImage"))["visitId"], bucket)


def handler(event: dict, context: Any = None) -> dict:
    bucket = os.environ["DATA_BUCKET"]
    store = _store()
    failures = []
    for rec in event.get("Records", []):
        try:
            _process(store, rec, bucket)
        except Exception:
            log.exception("failed to process stream record")
            failures.append({"itemIdentifier": rec["dynamodb"]["SequenceNumber"]})
    return {"batchItemFailures": failures}
