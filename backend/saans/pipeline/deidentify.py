"""Lambda: DynamoDB Streams (``visits`` and ``visit_events``) -> de-identified training copy in S3.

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


def _rebuild(store: Store, visit_id: str, bucket: str) -> str:
    """Write or remove the training copy of one visit from its current state. Returns what was done."""
    secret = _secret()
    try:
        visit = store.get_visit(visit_id)
    except NotFound:
        return "missing"  # the visit's REMOVE record handles deletion
    key = s3_key(visit.visit_date, record_key(secret, visit.visit_id))
    consented = False
    if visit.training_use and visit.consent_id:
        try:
            consented = store.get_consent(visit.caregiver_id, visit.consent_id).allows_training()
        except NotFound:
            consented = False
    if not consented:
        _delete(bucket, key)
        return "deleted"
    if visit.status not in ELIGIBLE:
        return "skipped"
    child = store.get_child(visit.child_id)
    caregiver = store.get_caregiver(visit.caregiver_id)
    record = build_record(
        visit, child, caregiver, store.events(visit.visit_id), store.child_visits(visit.child_id), secret
    )
    _put(bucket, key, record)
    return "written"


def _process(store: Store, record: dict, bucket: str) -> str:
    ddb = record["dynamodb"]
    table = _source_table(record)
    if table == "visit_events":
        return _rebuild(store, (ddb.get("Keys") or {}).get("visitId", {}).get("S", ""), bucket)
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
